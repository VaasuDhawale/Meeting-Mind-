"""
Finds action items in meeting text for the local engine: who has to do what, and by when.
OpenAI and Gemini return their own action items and do not use this module.
"""

import re
from typing import Any

# Capitalised words that can stand before "will" or beside a name but never name a person:
# pronouns, question words, sentence openers, days, and headings mistaken for speakers.
_NOT_A_NAME = frozenset("""
    i you he she it we they this that these those there here one others another people folks guys
    everyone everybody everything someone somebody something anyone anybody anything nobody nothing
    none all both each either neither some any many most few several
    the a an my your his her its our their who what which when where why how whoever whatever
    and but or so then also now next first finally if as because since while after before not only
    just maybe perhaps hopefully yes no ok okay right well sure please thanks welcome hello hi
    ask tell let remind
    today tomorrow tonight monday tuesday wednesday thursday friday saturday sunday
    meeting agenda attendees participants present minutes note notes transcript summary topic
    decision decisions action item items supporting documentation demo data
""".split())

# One word of a name: Priya, McDonald, D'Souza, José, Anne-Marie. "OpenCV" and "API" do not fit.
_NAME_WORD = (
    rf"(?!(?i:{'|'.join(_NOT_A_NAME)})\b)"
    r"(?:Ma?c|[A-Z]['’])?[A-ZÀ-Þ][a-zß-ÿ]+(?:-[A-ZÀ-Þ][a-zß-ÿ]+)?"
)
_NAME = rf"(?:(?:Dr|Mrs?|Ms|Prof)\.[ \t]+)?{_NAME_WORD}(?:[ \t]+{_NAME_WORD})?"

# "<Name> will <task>" or "<Name>, <Name> and <Name> will <task>". Only the keywords ignore case:
# a lowercase "we need" is not a name. "to" must lead into a verb, so "welcome Priya to the call"
# and "introduced Priya to David" are not tasks.
_ASSIGNMENT = re.compile(
    rf"(?<![\w'’-])(?:((?:{_NAME},\s+){{1,9}}{_NAME},?|{_NAME})\s+and\s+)?({_NAME})"
    # "Priya, our designer, will", but not the question "Priya, the new version, will it be ready"
    r"(?:,\s+(?=[a-z]|I\s)([^,.;:!?\n]{1,60}),"
    r"(?!\s+\w+\s+(?:I|we|you|he|she|it|they|the|that|this)\b))?"
    r"\s+((?i:will|must|should|needs\s+to)(?=,?\s)|(?i:to)(?=\s+[a-z])(?!\s+(?:be|the|an?|our|your"
    r"|my|his|her|their|this|that|these|those|all|you|us|me|him|them|it)\b))"
)
# "Priya will be on leave", "David will not attend" and "Alex will need the slides" give no task,
# but "Priya will be responsible for the slides" and "David must not forget the slides" do.
_STATEMENT = re.compile(
    r"""(?:
        will\s+(?:(?:\w+ly|also|still|just)\s+)*(?:
            not | never | no\s+longer
          | be(?!\s+(?:(?:\w+ly|also)\s+)*(?:
                (?!(?:travell?ing|leaving|missing|staying|coming)\b)\w+ing | able | ready
              | responsible | in\s+charge | on\s+(?:call|duty) | assigned
              | t?here\s+to | the | our | your | an?(?!\s+(?:bit|little)\b)
            )\b)
        )
      | (?:will|must|should)\s+(?:(?:\w+ly|also|still|just)\s+)*(?:
            know | like | love | feel | want | need(?!\s+to\b) | be\s+(?:done|back|fine|happy|glad)
        )
    )\b""",
    re.IGNORECASE | re.VERBOSE,
)
# The word before a name. "If Priya needs to leave" is not a task, "ask Alex to check it" belongs
# to the task of the person who asks, and "thanks, Priya, David will" gives Priya no task.
_CONDITIONS = {
    "if", "when", "whenever", "unless", "whether", "until", "before", "once", "after", "as",
    "how", "what", "which", "where", "why", "who",
}
_REQUESTS = {"ask", "tell", "remind", "help", "get", "invite", "allow", "for", "to", "with"}
_GREETINGS = {"thanks,", "you,", "hi,", "hello,", "hey,", "sorry,"}

# "Attendees: A, B" on one line, or one name per line up to a blank line or the next heading.
_ATTENDEE_LIST = re.compile(
    r"\b(?:attendees|participants)\W*:([ \t]*\S.*|(?:[ \t]*\n[ \t]*\S[^\n:]*(?=\n|$))+)",
    re.IGNORECASE,
)

_DAY = r"(?:mon|tues?|wed(?:nes)?|thu(?:rs?)?|fri|sat(?:ur)?|sun)(?:day)?"
_MONTH = (
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?"
    r"|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
)
_PART = r"(?:morning|afternoon|evening|night)"
_PERIOD = r"(?:week(?:end)?|month|quarter|year|sprint)"

# One date or time. Other words after "on", "by" or "before" belong to the task, as in "working
# on the login page", "delivered on time" or "reduced by 50 percent".
_DATE = rf"""(?:
    (?:(?:this|next|coming|the\s+following)\s+)?{_DAY}(?:\s+{_PART})?          # next Friday morning
  | (?:(?:(?:the\s+)?day\s+after\s+)?tomorrow|today|tonight)(?:\s+{_PART})?    # tomorrow evening
  | this\s+{_PART}
  | (?:the\s+)?\d\d?(?:st|nd|rd|th)?\s+(?:of\s+)?{_MONTH}                      # 15 January
  | {_MONTH}(?:\s+\d\d?(?:st|nd|rd|th)?)?                                     # January 15
  | (?:the\s+)?\d\d?(?:st|nd|rd|th)(?!\s+(?!(?:at|by|before|or|and|so|if)\b)\w)   # the 15th
  | 20[2-9]\d
  | \d\d?/\d\d?(?:/\d\d(?:\d\d)?)? | \d\d?[.-]\d\d?[.-]\d\d(?:\d\d)? | \d{{4}}-\d\d-\d\d
  | \d\d?(?:[:.]\d\d)?\s*[ap]\.?m\.? | \d\d?:\d\d | \d\d?\s+o['’]clock | noon | midnight | lunch
  | (?:(?:early|late|mid)[\s-]+)?(?:(?:the\s+)?(?:this|next|following|coming)\s+{_PERIOD}|{_MONTH})
  | the\s+weekend
  | (?:the\s+)?(?:start|beginning|middle|end|close|(?:first|second|third|last)\s+week)\s+of\s+
    (?:(?:the|this|next)\s+)?(?:day|business|today|tomorrow|{_PERIOD}|{_DAY}|{_MONTH})
  | (?:month|quarter|year)[\s-]+end | eod | eow | eom | cob | q[1-4]
)"""
# "Friday at 5 PM", "January 15, 2027"
_DATES = rf"{_DATE}(?:(?:,|\s+(?:at|on|by|before|in|or|and))?\s+{_DATE}){{0,3}}"

# Events are deadlines after "by" and "before" only: "notes on the call" has no deadline.
_EVENT = rf"""(?:
    (?:the|our|your|this|next|(?:{_DAY}|tomorrow)['’]s)\s+(?:\w+\s+){{0,3}}
    (?:meeting|demo|review|release|launch|presentation|deadline|call|submission|evaluation|viva
      |exam|class|workshop|conference)
  | (?:the\s+)?end\s+of\s+(?:(?:the|this|our)\s+)?\w+(?:\s+\w+)?
)"""

# "tomorrow" and "next week" need no preposition, but "the agenda for tomorrow" is not a deadline.
_NOT_AFTER = "".join(rf"(?<!\b{word})" for word in (
    "for", "of", "from", "to", "in", "until", "till", "about", "after", "since", "than", "and",
    "or", "the", "during",
))
# Nor is the past: "the bug reported on Monday", "the work done this week".
_NOT_PAST = "(?<!ed)(?<!done)(?<!made)(?<!found)(?<!held)"
_SOON = (
    r"(?:(?:early|late|later|sometime|first\s+thing)\s+)?"
    rf"(?:(?:this|next)\s+(?:{_DAY}|{_PART}|week(?:end)?|month)|today|tomorrow|tonight)"
)

# Words that lead to the next person or sentence: ", and after that David will", ", so maybe we".
# But ", so we can check it" is the purpose of the task.
_MAYBE = r"""(?:right|okay|ok|yes|yeah|sure|please|actually|basically|obviously|definitely|hopefully
    |probably|maybe|perhaps|ideally|preferably|uh|um|er|of\s+course|you\s+know
    |I\s+(?:think|guess|hope|believe|suppose))"""
_LEAD = r"""(?:and|but|or(?!\s+so\b)|then|also|now|next|later|finally|again|here|plus|instead
    |whereas|meanwhile|similarly|likewise|so(?!\s+\S+\s+(?:can|could|don['’]t|doesn['’]t|won['’]t)\b)
    |(?:after|with)\s+that|in\s+the\s+meantime|at\s+the\s+same\s+time|besides(?:\s+that)?
    |this\s+time|(?:which|that)\s+means(?:\s+that)?)"""
_LINK = rf"(?:{_LEAD}|{_MAYBE})\b"
# After "and", a longer phrase can do the same: ", and from there David will"
_PHRASE = r"""(?:if|when|once|after|before|as|by|for|from|to|in|on|at|with|without|during|until
    |based|depending|regardless|apart)(?:\s+(?!(?:and|or|but|if|when|where|which|who)\b)[\w'’-]+)"""

_FLAGS = re.IGNORECASE | re.VERBOSE
_BY_DATE = rf"\s(?:by|(?:on\s+or\s+)?before)\s+{_DATES} | \sbefore\s+{_EVENT}"
_NEXT_WEEK = rf"\s{_SOON}(?:\s+{_PART})?(?:(?:\s+(?:at|on|by|in))?\s+{_DATES})?"
_DEADLINE_AT_END = re.compile(
    rf"""(?:
        {_BY_DATE} | {_NOT_PAST}\s(?:on\s+{_DATES}|by\s+{_EVENT})
      | {_NOT_AFTER}(?:{_NOT_PAST}|(?=\s(?:next|tomorrow|tonight))){_NEXT_WEEK}
    )$""",
    _FLAGS,
)
# "By Friday, Priya will", "..., and maybe on Friday Priya will". But the date belongs to the task
# before it in "..., hopefully by Friday, Priya will".
_DEADLINE_FIRST = re.compile(
    rf"""(?:,|(?:^|\b(?:that|while|{_LEAD}))(?:,?\s*{_MAYBE},?)?|\b{_MAYBE}(?!.{{0,60}},\s*$))
    ({_BY_DATE} | \son\s+{_DATES} | {_NEXT_WEEK}),?(?:\s+{_MAYBE},?)?\s*$""",
    _FLAGS,
)
_LINK_BEFORE = re.compile(rf"\b(?:that|while|{_LINK}),?\s*$", _FLAGS)
# The end of a task before the next person or sentence: ", and once that is done", " because".
# Not cut: "wait a while and", "finish by then and", "do so and", "ten or so and"
_LINK_AT_END = re.compile(
    rf"""(?:,|(?<!\ba)(?<!\bby)(?<!\bdo)(?<!\bor)(?<!\buntil)
        \s(?=(?:and|but|or|so|then|also|while|whereas|because|since)\b))
    (?:\s*(?:{_LINK}|while|because|since|so\s+that|only),?){{1,6}}
    (?:(?:(?<=\band)|(?<=\band,)|(?<=\bbut)|(?<=\bso)|(?<=\bthen))\s+
        (?:{_PHRASE}{{1,6}} | (?:if|when|once|after|before|as|in\s+case)(?:\s+[\w'’-]+){{1,6}},)
    )?\s*$""",
    _FLAGS,
)
_DEADLINE_INSIDE = re.compile(
    rf"\b(?:by|(?:on\s+or\s+)?before)\s+{_DATES}(?![\w'’-])", _FLAGS
)
_CAPITALISED = re.compile(
    rf"^\w+|\b(?:{_DAY}|{_MONTH})\b|(?:(?<=^by\s)|(?<=^before\s))(?:today|tomorrow|tonight)", _FLAGS
)


def known_people(speakers: list[dict[str, Any]], text: str) -> list[str]:
    """Names from speaker labels and attendee lists, without bullets, roles or email addresses."""
    entries = [speaker["name"].splitlines()[-1] for speaker in speakers]
    for listed in _ATTENDEE_LIST.findall(text):
        entries += re.split(r"[,;\n]|\s+and\s+", listed)
    names = [re.sub(r"\s+[-–—(<\[|].*", "", e.strip(" \t\r-*•.)0123456789")) for e in entries]
    # Longer entries are sentences that follow the list on the same line
    return [
        name for name in dict.fromkeys(names)
        if 0 < len(name.split()) < 5 and _NOT_A_NAME.isdisjoint(name.lower().split())
    ]


def _find_owner(name: str, keyword: str, people: list[str]) -> str | None:
    """Full name of the known person, else the name as spoken; None if it may not be a person."""
    def words(person: str) -> set[str]:
        return set(person.lower().split()) - {"dr.", "mr.", "mrs.", "ms.", "prof."}

    # Compare whole words: "he" must not match "Chen".
    matches = [p for p in people if words(name) <= words(p) or words(p) <= words(name)]
    if not matches and keyword.lower() == "to":
        return None  # any word can stand before "to", as in "Happy to help"
    fullest = max([name, *matches], key=lambda person: len(words(person)))
    # With two attendees called Priya, keep "Priya" instead of guessing which one was meant.
    return fullest if all(words(p) <= words(fullest) for p in matches) else name


# Said in passing and left out of the task: ", right?", ", I think,", ", hopefully by Friday".
_ASIDE = re.compile(
    rf"""(?:(?<=\band)|(?<=\bor)|(?<=\bbut)),\s+{_MAYBE},   # "and, I think, the slides"
      | \s?,\s+(?:{_MAYBE}|(?:let['’]?s\s+)?say)
        (?=,|$|{_BY_DATE}|\s(?:on\s+{_DATES}|by\s+{_EVENT}|{_SOON}))
      | \s?,\s+(?:no|thanks|thank\s+you|correct|then|too|well|like|sir|ma['’]?am|guys|by\s+the\s+way
          |as\s+(?:always|usual|planned|(?:(?:we|I)\s+)?(?:agreed|discussed|mentioned|said)))
        (?=,|$)
    """,
    _FLAGS,
)
_VERB = r"""(?:(?:is|are|was|were|has|had|does|did|will|would|can|could|shall|should|must|might)
    (?:n['’]t|not)? | (?:won|can|shan)['’]t | (?-i:may) | (?:have|do)(?:n['’]t)?
    | (?:needs?|wants?)(?=\s+(?:to|it|them|us|the|an?|more|some|our|his|her|their)\b)
    | starts|begins|ends|closes|opens|arrives|leaves|expires|goes|comes|takes|says|said|asked)\b"""

# From here on it is no longer the task: ", and we will meet on Friday", ", can you check it?".
# A capital letter can be the only sign: "explain it again So you might get two files".
_NEXT_SENTENCE = re.compile(
    rf"""(?:,\s+ | (?<!\bby)(?<!\buntil)\s+(?=(?:and|but|or|then|also|plus|whereas|meanwhile)\s
        |(?-i:So|We|You|He|She|They|It|This|That|These|Those|There)\b))
    (?:(?:{_LINK},?\s+){{1,4}}(?:(?:on\s+{_DATES}|{_SOON}),?\s+)?
      | (?:(?:on\s+{_DATES}|{_SOON})\s+)?)
    (?:
        (?:I|we|he|she)(?!\w|\s+(?:by|before|on|at|in|about|to|for|with|and|or)\b)
      | (?:you|this|that|these|those|there)(?:['’]\w+|\s+{_VERB}) | let['’]s\b
      | (?:(?:what|how|when|where|why|who)\s+)?(?:
            (?!(?:have|do|might)\b){_VERB}\s+(?:it|this|that|there|everyone|anyone)
          | {_VERB}\s+(?:I|we|you|he|she|they)
        )\b
    )""",
    _FLAGS,
)
# These stay in the task, but a date in them is not the deadline: ", if the client agrees by
# Friday", ", which is broken since Monday", "so that we can review it on Monday".
_SIDE_CLAUSE = re.compile(
    rf"""(?:
        (?:^|,\s+)(?:if|unless|when|once|while|until|because|since|as(?!\s+well\b)|so|but|which|who
          |where|although|though|after|otherwise|in\s+case)
      | \s+(?:so\s+that|because|unless|as\s+soon\s+as|in\s+case|otherwise
          |(?:once|until|when|while|since|so)\s+(?:the|an?|our|my|your|his|her|their|we|I|you|he
            |she|it|they)
          |after\s+(?:we|I|you|he|she|it|they))
    )\b[^,]*(?:,|$)
    | ,?\s+(?:(?:but\s+)?not|starting|beginning|especially|except)
      \s+(?:(?:by|before|on|until|till|from)\s+)?{_DATES}
    # No "and" or "or" before the last part, so it is not a list: ", the portal closes on Friday"
    | ,\s+(?:the|an?|our|my|your|his|her|their)\b(?:(?!\b(?:and|or|by|before)\b)[^,])*$""",
    _FLAGS,
)
# The same for another subject: ", and the client will check it on Monday", ", and for the demo we
# have a room on Friday". "the tests we have" is not one.
_CLAUSE = rf"""(?:
        (?:I|we|you|he|she|it|they|this|that|these|those|there|everyone|everybody|nobody|someone
          |people)(?:['’]\w+|\s+{_VERB})
      | {_VERB}\s+(?:I|we|you|he|she|they)\b
      | (?:(?-i:{_NAME})
          | (?:the|an?|our|my|your|his|her|their|all|both|one|some)
            (?:\s+(?!(?:that|which|who|to|and|or|I|we|you|he|she|it|they)\b)[\w'’-]+){{1,6}}?
        )\s+{_VERB}
    )"""
_OTHER_SUBJECT = re.compile(
    rf"""(?:,\s+|\s+(?=(?!so\b){_LINK}\s))(?:
        (?:{_LINK},?\s+){{0,4}}(?:(?:it|they|please)\b | {_CLAUSE})
      | (?:{_LINK},?\s+){{1,4}}
        (?:\w+ly | {_PHRASE}{{1,6}}?),?\s+{_CLAUSE}
    )""",
    _FLAGS,
)
# "make sure that the slides, the demo and the video are": not another subject, up to the verb.
_MAKE_SURE = re.compile(
    r"\b(?:sure|ensure|(?:check|confirm|verify|see|test)\s+(?:that|whether|if))\b"
    r"(?:.*?\b(?:is|are|has|have|can|works?|(?:will|should)\s+be)\b)?",
    re.IGNORECASE,
)
# But this is the deadline: ", we need it by Friday", "so that it is online by Friday".
_DUE = re.compile(
    rf"""(?:
        (?<!n['’]t\s)(?<!not\s)\b(?:needs?|wants?)\s+(?:it|them|this|that)
      | \b(?:it|they|this|that|these|those)(?:['’](?:s|re|ll))?
        (?:\s+(?!(?:not|never|was|were|been)\b)\w+){{0,3}}?\s+(?:due|needed|ready|done|finished)
      | \bwhich\s+(?:is|are)\s+(?:due|needed)
      | \bso(?:\s+(?!(?:not|never|please|\w+n['’]t)\b)[\w'’-]+){{1,15}}?(?=\s+(?:by|before)\s)
    )(\s+(?:by|before|on)\s+{_DATES})(?![\w'’-])""",
    _FLAGS,
)
_SEPARATORS = " ,;.!?-*•"  # what can stand before or after a task


def _up_to(clause: re.Pattern[str], text: str) -> str:
    """The text before the first such clause that is not part of "make sure that ..."."""
    sure = _MAKE_SURE.search(text)
    for match in clause.finditer(text):
        at = match.start()
        # "make sure that A is ready and we have access" is one task, unlike ", and we", "and then"
        new_clause = text[at] == "," or " then " in match[0]
        if not sure or at + 1 < sure.start() or (at >= sure.end() and new_clause):
            return text[:at]
    return text


def _read_task(spoken: str, person_follows: bool) -> tuple[str, str | None]:
    """Split "send the report, I think, by friday" into "send the report" and " by friday"."""
    spoken = " ".join(spoken.split())
    if person_follows:
        spoken = _LINK_AT_END.sub("", spoken)
    spoken = _ASIDE.sub("", spoken.rstrip(_SEPARATORS))
    task = _up_to(_NEXT_SENTENCE, spoken)
    if task != spoken:  # + 1: a comma there matters, as in ", and for a caterer, we will"
        task = _LINK_AT_END.sub("", spoken[: len(task) + 1])
    task = re.sub(r" (?:and|but|or)$|, so$", "", task.strip(_SEPARATORS)).rstrip(_SEPARATORS)

    main_clause = _up_to(_OTHER_SUBJECT, _SIDE_CLAUSE.sub(",", task))
    # "do it today, no matter what": the date can also stand before the last comma
    shorter = re.sub(r",\s+(?!(?:and|or|then|but)\b)[^,]*$", "", main_clause)
    for part in (main_clause.rstrip(_SEPARATORS), shorter):
        if match := _DEADLINE_AT_END.search(part):
            return task.removesuffix(match[0]).rstrip(_SEPARATORS), match[0]
    # "send it by Friday for review": keep the whole task, but show the date
    dates = _DEADLINE_INSIDE.findall(main_clause) or _DUE.findall(spoken)
    return task, dates[-1] if dates else None


def _display_date(deadline: str) -> str:
    """Turn " by friday" into "By Friday"."""
    deadline = re.sub(r"\b([ap])\.m$", r"\1.m.", deadline.strip(), flags=re.IGNORECASE)
    return _CAPITALISED.sub(lambda word: word[0].capitalize(), deadline)


def find_assignments(text: str, people: list[str]) -> list[tuple[str, str, str | None]]:
    """Return (owner, task, deadline) for every person who is given a task in this text."""
    # The patterns expect single spaces, but text from a PDF can have more
    text = "\n".join(" ".join(line.split()) for line in text.splitlines() if line.strip())
    found: list[tuple[str, int, int, str, str | None]] = []
    begin = 0
    for match in _ASSIGNMENT.finditer(text):
        listed, name, aside, keyword = match.groups()
        owner = _find_owner(name, keyword, people)
        before = text[begin : match.start()]
        previous = (before.rsplit(None, 1) or [""])[-1].lower()
        if not owner or previous in _CONDITIONS:
            continue
        if found and keyword.lower() == "to" and previous in _REQUESTS:
            continue

        # Who: "Priya, David and Alex will" has three owners if the sentence starts with the list
        start = match.start(2)
        partners = re.split(r",\s*", listed.rstrip(",")) if listed else []
        date_first = _DEADLINE_FIRST.search(" " + before)
        if date_first:
            start = max(0, begin + date_first.start() - 1)
        elif (
            _LINK_BEFORE.search(before[-30:])
            or not previous.strip(_SEPARATORS)
            or (previous[-1] in ",:;.!?" and previous not in _GREETINGS)
        ):
            start = match.start()
        elif found:
            partners = []  # "Priya will show Alex and David will": Alex is not an owner
        elif "," in (listed or ""):
            partners = [] if listed.endswith(",") else partners[-1:]
        if found and previous == "and" and not all(_find_owner(p, "to", people) for p in partners):
            partners, start = [], match.start(2)  # "Priya will call Sam and Tom and David will"
        owners = [o for o in (_find_owner(p, keyword, people) for p in partners) if o]
        owner = f"{', '.join(owners)} and {owner}" if owners else owner

        begin = match.end()
        together = f"{aside}, " if re.match(r"(?:along |together )?with\b", aside or "") else ""
        if _STATEMENT.match(text, match.start(4)):
            owner = ""  # nobody's task, but the task before it ends here
        found.append((owner, start, begin, together, date_first and date_first[1]))

    assignments = []
    for i, (owner, _, begin, together, date_first) in enumerate(found):
        # One person's task ends where the next person's begins.
        person_follows = i + 1 < len(found)
        end = found[i + 1][1] if person_follows else len(text)
        task, deadline = _read_task(text[begin:end], person_follows)
        task, deadline = together + task, deadline or date_first
        if owner:
            assignments.append((owner, task, _display_date(deadline) if deadline else None))
    return assignments
