"""Chinese word prediction engine - optimized with jieba dictionary."""

import os
import re
from collections import defaultdict
from threading import Lock

import jieba

# Maximum words to load into the prediction trie
MAX_TRIE_WORDS = 15000

# Frequency threshold for loading into trie
MIN_FREQ_THRESHOLD = 50


class TrieNode:
    __slots__ = ('children', 'is_word', 'freq', 'word')

    def __init__(self):
        self.children = {}
        self.is_word = False
        self.freq = 0
        self.word = ''


class WordPredictor:
    """Chinese word/phrase predictor using jieba + trie + phrase map."""

    def __init__(self):
        self._root = TrieNode()
        self._word_freq = {}           # word -> frequency (full jieba dict)
        self._bigram = defaultdict(lambda: defaultdict(int))
        self._total_words = 0
        self._lock = Lock()
        self._history = []
        self._initialized = False

        # Common phrase completion map
        self._phrase_map = self._build_phrase_map()

    def initialize(self, user_dict_path=None):
        """Initialize predictor - load jieba dict into trie (top words only)."""
        if self._initialized:
            return

        # Ensure jieba is initialized
        jieba.initialize()

        # Load jieba word frequencies from its internal FREQ dict
        word_freq = {}
        if hasattr(jieba.dt, 'FREQ') and jieba.dt.FREQ:
            word_freq = dict(jieba.dt.FREQ)

        if not word_freq:
            # Try loading from jieba dict file
            jieba_dict_path = os.path.join(
                os.path.dirname(jieba.__file__), 'dict.txt'
            )
            if os.path.exists(jieba_dict_path):
                word_freq = self._load_dict_file(jieba_dict_path)

        # Store full frequency map
        self._word_freq = word_freq

        # Build trie from top frequent words only (for performance)
        sorted_words = sorted(
            word_freq.items(),
            key=lambda x: -x[1]
        )

        # Filter: words up to 8 chars, above threshold
        filtered = [
            (w, f) for w, f in sorted_words
            if len(w) <= 8 and f >= MIN_FREQ_THRESHOLD
        ]

        # Take top N
        top_words = filtered[:MAX_TRIE_WORDS]

        for word, freq in top_words:
            self._add_to_trie(word, freq)

        # Add phrase map words to trie too
        for key, phrases in self._phrase_map.items():
            # Ensure key is in trie
            if key not in self._word_freq:
                self._add_to_trie(key, 500)
            for phrase in phrases:
                if phrase not in self._word_freq:
                    self._add_to_trie(phrase, 200)

        # Load user custom dictionary
        if user_dict_path and os.path.exists(user_dict_path):
            custom_words = self._load_dict_file(user_dict_path)
            for word, freq in custom_words.items():
                self._add_to_trie(word, freq)
                self._word_freq[word] = freq

        self._initialized = True

    def _load_dict_file(self, path):
        """Load dictionary file in jieba format."""
        word_freq = {}
        try:
            with open(path, 'r', encoding='utf-8') as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith('#'):
                        continue
                    parts = line.split()
                    if len(parts) >= 2:
                        word = parts[0]
                        freq = int(parts[1])
                        word_freq[word] = freq
        except Exception:
            pass
        return word_freq

    def _add_to_trie(self, word, freq=1):
        """Add a word to the trie."""
        if not word or not isinstance(word, str):
            return

        node = self._root
        for char in word:
            if char not in node.children:
                node.children[char] = TrieNode()
            node = node.children[char]

        if not node.is_word or freq > node.freq:
            node.is_word = True
            node.freq = freq
            node.word = word

        # Build char-level bigrams
        for i in range(len(word) - 1):
            c1, c2 = word[i], word[i + 1]
            self._bigram[c1][c2] += freq

        self._total_words += 1

    def add_custom_word(self, word, freq=100):
        """Add a custom word with frequency."""
        self._add_to_trie(word, freq)
        self._word_freq[word] = freq

    # ── Prediction APIs ──────────────────────────────────────────────

    def predict_by_prefix(self, prefix, max_results=6):
        """Predict words by character prefix (联想)."""
        if not prefix:
            return []

        with self._lock:
            node = self._root
            for char in prefix:
                if char not in node.children:
                    return []
                node = node.children[char]

            candidates = []
            self._collect_words(node, candidates)

            # Sort by frequency desc, then by length asc (shorter first)
            candidates.sort(key=lambda x: (-x[1], len(x[0])))

            results = [w for w, _ in candidates[:max_results]]

            # Boost prefix itself if it's a word
            for w, f in candidates:
                if w == prefix:
                    results = [w] + [r for r in results if r != w]
                    break

            return results[:max_results]

    def predict_next_word(self, context, max_results=5):
        """Predict next word based on context (上下文联想)."""
        if not context:
            return self.predict_by_prefix('', max_results)

        with self._lock:
            words = list(jieba.cut(context))
            if not words:
                return []

            last_word = words[-1]

            # Use jieba's built-in co-occurrence if available
            # Fallback: character-based prediction
            last_char = last_word[-1] if last_word else ''

            results = []
            if last_char in self._bigram:
                next_chars = sorted(
                    self._bigram[last_char].items(),
                    key=lambda x: -x[1]
                )[:max_results * 2]

                for char, _ in next_chars:
                    prefix = last_char + char
                    words_with_prefix = self.predict_by_prefix(prefix, 2)
                    for w in words_with_prefix:
                        if w not in results and len(results) < max_results:
                            results.append(w)

            return results[:max_results]

    def predict_combined(self, prefix, context='', max_results=6):
        """Combined prediction with context-aware re-ranking."""
        prefix_results = self.predict_by_prefix(prefix, max_results * 2)
        if not prefix_results:
            return []

        if context:
            context_words = list(jieba.cut(context))
            context_last = context_words[-1] if context_words else ''

            def score(word):
                s = 0.0
                if context_last:
                    # Boost words that share last char with context
                    if word[0] == context_last[-1]:
                        s += 1.5
                return s

            prefix_results.sort(key=lambda w: (
                -score(w),
                -self._word_freq.get(w, 0),
                len(w)
            ))

        return prefix_results[:max_results]

    def get_suggestions(self, current_text, max_results=6):
        """Get smart suggestions based on current text."""
        if not current_text:
            return []

        suggestions = []

        # 1. Phrase completion
        phrases = self._match_phrases(current_text)
        for p in phrases:
            if p not in suggestions:
                suggestions.append(p)

        # 2. Next word prediction
        next_words = self.predict_next_word(current_text, max_results)
        for w in next_words:
            if w not in suggestions and len(suggestions) < max_results:
                suggestions.append(w)

        # 3. Prefix prediction from last character
        last_char = current_text[-1]
        if last_char and '一' <= last_char <= '鿿':
            prefix_words = self.predict_by_prefix(last_char, 3)
            for w in prefix_words:
                if w not in suggestions and len(suggestions) < max_results:
                    suggestions.append(w)

        return suggestions[:max_results]

    def _match_phrases(self, text):
        """Match text against phrase completion map."""
        if not text:
            return []

        results = []
        # Check each key that the text ends with
        for key in sorted(self._phrase_map.keys(), key=len, reverse=True):
            if text.endswith(key):
                for phrase in self._phrase_map[key]:
                    if phrase != text and phrase not in results:
                        results.append(phrase)
                break  # Only match longest key

        return results[:3]

    def update_history(self, text):
        """Update recognition history."""
        if not text:
            return
        words = list(jieba.cut(text))
        self._history.extend(words)
        if len(self._history) > 50:
            self._history = self._history[-50:]

    def get_word_frequency(self, word):
        """Get word frequency."""
        return self._word_freq.get(word, 0)

    def _collect_words(self, node, result, max_depth=8):
        """Collect all words under a trie node (DFS limited)."""
        if node.is_word:
            result.append((node.word, node.freq))
        if max_depth <= 0:
            return
        for child in node.children.values():
            self._collect_words(child, result, max_depth - 1)

    def clear_history(self):
        """Clear recognition history."""
        self._history.clear()

    @staticmethod
    def _build_phrase_map():
        """Build common Chinese phrase completion map."""
        return {
            '谢谢': ['谢谢大家', '谢谢你们', '谢谢各位', '谢谢您的支持', '谢谢你了'],
            '你好': ['你好吗', '你好啊', '你好呀', '你好，请问', '你好朋友'],
            '我': ['我们', '我想', '我觉得', '我认为', '我建议', '我了解', '我明白'],
            '你': ['你们', '你好', '你的', '你是', '你要', '你有'],
            '他': ['他们', '他的', '他是', '他有', '他说'],
            '她': ['她们', '她的', '她是', '她有', '她说'],
            '不': ['不是', '不好', '不行', '不能', '不会', '不要', '不错'],
            '很': ['很好', '很多', '很大', '很高兴', '非常感谢', '很久'],
            '就': ['就是', '就要', '就行', '就好了', '就这样'],
            '这': ['这个', '这里', '这些', '这样', '这么', '这次'],
            '那': ['那个', '那里', '那些', '那样', '那么', '那次'],
            '什么': ['什么事', '什么东西', '什么情况', '什么时候', '什么地方'],
            '怎么': ['怎么办', '怎么样', '怎么回事', '怎么处理', '怎么解决'],
            '为': ['为什么', '为了', '为什么', '为什么'],
            '因': ['因为', '因此', '因为', '因为'],
            '所': ['所以', '所有', '所以说', '所以'],
            '可': ['可以', '可能', '可是', '可以吗', '可以的'],
            '还': ['还是', '还有', '还要', '还可以', '还行', '还好'],
            '没': ['没有', '没关系', '没问题', '没想到', '没事'],
            '对': ['对不起', '对于', '对的', '对吗', '对于'],
            '关': ['关于', '关系', '关注', '关心', '关键'],
            '在': ['在吗', '在这里', '在那里', '在哪儿'],
            '是': ['是的', '是吗', '是不是', '是的'],
            '有': ['有没有', '有的', '有可能', '有效', '有关'],
            '到': ['到底', '到了', '到达', '到目前为止'],
            '出': ['出来', '出去', '出现', '出发', '出发'],
            '上': ['上班', '上次', '上面', '上课', '上网'],
            '下': ['下午', '下次', '下面', '下课', '下载'],
            '大': ['大家', '大学', '大型', '大概', '大量', '大会'],
            '小': ['小时', '小姐', '小说', '小心', '小朋友'],
            '中': ['中国', '中文', '中心', '中间', '中午'],
            '家': ['大家', '国家', '家里', '回家', '家庭'],
            '国': ['中国', '国家', '国际', '国内', '国外'],
            '工': ['工作', '公司', '工厂', '工资', '工程师'],
            '时': ['时间', '时候', '时代', '小时', '及时'],
            '发': ['发送', '发展', '发现', '发生', '发布', '发表'],
            '电': ['电话', '电脑', '电视', '电影', '电子', '电梯'],
            '多': ['多少', '很多', '多久', '多种', '多谢', '多久'],
            '好': ['好的', '好的吧', '好像', '好吧', '好的', '好吃'],
            '要': ['要求', '需要', '不要', '要是', '重要', '主要'],
            '会': ['会议', '不会', '社会', '机会', '大会', '会计'],
            '生': ['生活', '生产', '学生', '先生', '生日', '生命'],
            '新': ['新的', '新闻', '新年', '新版本', '新消息', '新功能'],
            '年': ['年度', '年龄', '新年', '年份', '今年', '明年'],
            '天': ['今天', '明天', '昨天', '天气', '每天', '星期天'],
            '昨': ['昨天', '昨日'],
            '今': ['今天', '今年', '今日', '今早'],
            '明': ['明天', '明年', '明早', '明日', '明白'],
            '晚': ['晚上', '晚安', '今晚', '晚点', '早晚'],
            '早': ['早上', '早安', '早晨', '今早', '早晨'],
            '请': ['请问', '请', '请求', '邀请', '申请', '请教'],
            '帮': ['帮助', '帮忙', '帮我', '帮手', '帮忙'],
            '重': ['重要', '重新', '重点', '重复', '重视'],
            '网': ['网络', '网站', '网上', '网友', '互联网'],
            '手': ['手机', '手工', '手心', '手指', '手机号', '手头'],
            '机': ['手机', '电脑', '飞机', '机器', '机会', '机关'],
            '号': ['号码', '账号', '信号', '符号', '挂号'],
            '名': ['名字', '名称', '名片', '用户名', '名次'],
            '信': ['信息', '信任', '信心', '信号', '信仰', '信用'],
            '话': ['电话', '说话', '话题', '讲话', '普通话'],
            '路': ['路上', '马路', '路线', '思路', '道路'],
            '车': ['汽车', '火车', '打车', '车站', '车子', '车辆'],
            '开': ['开始', '开车', '开会', '开心', '开发', '开启'],
            '收': ['收到', '收费', '收入', '收益', '收藏', '收获'],
            '最': ['最后', '最好', '最近', '最大', '最终', '最新'],
            '每': ['每天', '每个', '每次', '每月', '每年', '每人'],
            '些': ['这些', '那些', '一些', '哪些', '某些'],
            '几': ['几个', '几年', '几次', '几', '几个', '几岁'],
            '第': ['第一', '第二', '第三', '第一次', '第二次'],
            '给': ['给予', '交给', '送给', '留给', '发给'],
            '看': ['看见', '看到', '看看', '看病', '看书', '看法'],
            '做': ['做事', '做工', '做法', '做梦', '做客', '做事'],
            '知': ['知道', '知识', '通知', '告知', '知名'],
            '学': ['学习', '学校', '大学', '学生', '学会', '同学'],
            '数': ['数据', '数字', '数量', '数学', '无数', '数据'],
            '文': ['文档', '文化', '文件', '文字', '文学', '文档'],
            '字': ['数字', '文字', '名字', '字体', '字母'],
            '件': ['文件', '条件', '事件', '案件', '邮件'],
            '点': ['点击', '地点', '一点', '有点', '点头', '观点'],
            '里': ['这里', '那里', '里面', '家里', '心里'],
            '意': ['意见', '意思', '意义', '同意', '注意', '意思'],
            '法': ['方法', '法律', '办法', '想法', '看法', '法律'],
            '方': ['方法', '方式', '方面', '方向', '对方', '方案'],
            '面': ['前面', '方面', '后面', '里面', '外面', '上面'],
            '后': ['后面', '以后', '后来', '后果', '最后'],
            '前': ['前面', '以前', '当前', '之前', '目前'],
            '问': ['问题', '提问', '访问', '疑问', '问题'],
            '题': ['问题', '题目', '主题', '话题', '课题'],
            '次': ['每次', '这次', '下次', '多次', '一次', '次数'],
            '种': ['各种', '一种', '种类', '多种', '品种'],
            '样': ['一样', '这样', '那样', '样子', '同样'],
            '用': ['使用', '应用', '用户', '用来', '用心', '用途'],
            '果': ['如果', '结果', '果然', '水果', '效果'],
            '人': ['人们', '大人', '男人', '女人', '老人', '人口'],
            '事': ['事情', '事件', '大事', '同事', '故事', '事实'],
            '心': ['心里', '心情', '关心', '开心', '用心', '心态'],
            '应': ['应该', '应用', '反应', '对应', '适应'],
            '于': ['关于', '对于', '由于', '终于', '基于'],
            '与': ['与其', '参与', '相与', '赠与', '与其'],
            '其': ['其他', '其中', '其实', '尤其', '其他'],
            '只': ['只有', '只是', '只能', '只要', '只管', '只是'],
            '以': ['可以', '以为', '所以', '以后', '以前', '以上'],
            '而': ['而且', '从而', '反而', '因而', '进而'],
            '但': ['但是', '不但', '但愿', '但'],
            '如': ['如果', '如此', '比如', '如何', '例如'],
            '者': ['或者', '作者', '患者', '前者', '后者'],
            '使': ['使用', '大使', '使命', '即使', '驱使'],
            '然': ['然后', '然而', '自然', '虽然', '当然', '突然'],
            '正': ['正在', '正常', '正式', '正确', '正好', '正常'],
            '更': ['更加', '更好', '更新', '更多', '更改', '更迭'],
            '已': ['已经', '已有', '已知', '早已'],
            '经': ['已经', '经过', '经验', '经常', '经济', '经理'],
            '等': ['等等', '等待', '等级', '平等', '等于'],
            '比': ['比如', '比较', '对比', '比例', '比如'],
            '别': ['别人', '别的', '区别', '特别', '告别'],
            '高': ['高兴', '高度', '高级', '提高', '高等', '高考'],
            '长': ['长期', '长度', '成长', '校长', '时长'],
            '成': ['成为', '成功', '成分', '完成', '成就', '成果'],
            '现': ['现在', '发现', '实现', '出现', '现场', '现状'],
            '想': ['想', '想要', '想法', '理想', '想象'],
            '觉': ['觉得', '感觉', '自觉', '发觉', '直觉'],
            '说': ['说话', '说明', '说服', '再说', '小说'],
            '报': ['报告', '报道', '报名', '报纸', '汇报', '报表'],
            '视': ['电视', '视频', '视觉', '忽视', '重视'],
            '影': ['电影', '影响', '影子', '摄影', '影片'],
            '图': ['图片', '图形', '图书', '意图', '地图'],
            '片': ['图片', '照片', '片刻', '卡片', '片面'],
            '打': ['打印', '打车', '打电话', '打开', '打算', '打扫'],
            '找': ['找', '找到', '寻找', '找工作', '找人'],
            '送': ['发送', '送给', '送别', '送行', '送']
        }
