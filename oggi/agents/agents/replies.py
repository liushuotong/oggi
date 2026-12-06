"""Interpret an answer in the context of the question currently on screen."""
import re
import unicodedata


def normalize(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().replace("’", "'").split()).rstrip(".!。").strip()


YES = {
    "y", "yes", "yep", "yeah", "yup", "ok", "okay", "sure", "absolutely", "certainly",
    "agreed", "approved", "confirmed", "please do", "please proceed", "go ahead", "proceed",
    "carry on", "do it", "run it", "run the plan", "sounds good", "looks good", "all good",
    "that works", "works for me", "i agree", "that sounds good", "that works for me", "sounds good to me", "fine by me", "let's go", "let's do it", "you have my approval",
    "好", "好的", "行", "成", "嗯", "嗯嗯", "是", "是的", "对", "可以", "可以的", "没问题", "同意",
    "确认", "继续", "开始", "运行", "执行", "开始执行", "执行计划", "照办", "就这样", "就这么办",
    "按计划来", "按计划执行", "按这个方案来", "照这个方案执行", "照这个来", "直接开始", "就按你说的办", "就按你说的来", "按你说的做", "直接跑", "跑起来", "开跑",
    "👍",
}
NO = {"n", "no", "nope", "cancel", "cancel it", "no thanks", "不同意", "不可以", "不行", "取消", "算了", "不用", "不", "否", "别跑了"}
HOLD = {"not yet", "not now", "hold on", "wait", "wait a bit", "先不用", "暂时不要", "先不跑", "等等", "等一下", "先等等"}


def question(text):
    return bool(re.search(r"[?？]|(?:吗|么|呢)[。.!！]?$|会不会|能不能|为什么|哪些|哪里|多久|多少|怎么|先看|先问|"
                          r"\b(?:what|where|why|when|how|which|whether|show me|explain)\b|^(?:can|could|will|would|does|is)\b", text, re.I))


def plain_reply(text):
    value = normalize(text)
    if value in NO:
        return "decline"
    if value in HOLD:
        return "hold"
    if question(value):
        return "question"
    # Every clause must independently approve. “Yes, but ...” stays unresolved.
    parts = re.split(r"\s*[,，。!！]+\s*", value)
    for part in parts:
        part = re.sub(r"^(?:那你就|那你|那就|那|请)", "", part)
        part = re.sub(r"(?:吧|啊|呀|啦|呗)$", "", part)
        part = re.sub(r"^please\s+|\s+please$", "", part)
        if part not in YES and not re.fullmatch(r"(?:就)?(?:按|照)(?:这|这个|你的|原|当前)?(?:计划|方案|样|么)(?:来|做|办|跑|执行)", part):
            return None
    return "approve"
