import re


def select(text, agents, default_agent, default_thread="new"):
    names = {name.casefold(): name for name in agents}
    if default_agent not in agents or len(names) != len(agents) or not all(names):
        raise ValueError("Invalid agent names or fallback")
    choices = "|".join(map(re.escape, sorted(names, key=len, reverse=True)))
    name = rf"({choices})(?![\w'’\u0300-\u036f])"
    join = r"(?:\s*,\s*(?:and\s+)?|\s+and\s+|\s*&\s*)"
    prefix = r"^\s*(?:(?:hey|hi|hello|okay|ok)[, ]+)?(?:(?:can you |please )?ask )?"
    folded = text.casefold()
    match = re.match(prefix + name, folded)
    following = re.compile(join + name)
    targets = []
    while match:
        targets.append(names[match[1]])
        match = following.match(folded, match.end())
    if not targets:
        targets.append(default_agent)
    result = {n: agents[n].get("thread", default_thread) for n in targets}
    if not set(result.values()) <= {"main", "new"}:
        raise ValueError("Unknown thread policy")
    return result
