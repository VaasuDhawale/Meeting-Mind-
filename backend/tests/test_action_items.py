"""Action items name real owners and use the field names every consumer reads."""

import time

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.services.action_items import find_assignments
from app.services.nlp_ai_service import run_local_ml_pipeline, sanitize_llm_intelligence_result


def local_action_items(sentence):
    result = run_local_ml_pipeline(
        sentence,
        {"duration_seconds": 60.0},
        document_structure={"full_text": "Attendees: Priya Sharma, David Chen"},
        session_title="Engineering Sync",
    )
    assert result["session_type"] == "business_meeting"
    return result["action_items"]


@pytest.mark.asyncio
async def test_faculty_demo_returns_only_the_two_real_tasks():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/api/v1/sessions/demo")
        assert response.status_code == 200
        session = response.json()
        await client.delete(f"/api/v1/sessions/{session['id']}")

    tasks = [(item["assignee"], item["task"], item["due_date"]) for item in session["action_items"]]
    assert tasks == [
        ("Priya Sharma", "Prepare the benchmark evaluation report", "By Tomorrow"),
        ("David Chen", "Finalize the PDF download and UI layout", "By Thursday"),
    ]


@pytest.mark.parametrize("sentence", [
    "Today we need to verify that the pipeline is working end to end.",
    "Yes, and we decided to support both cloud and local models.",
    "The system automatically delegates to our local pipeline.",
    "Welcome everyone to the architecture review.",
])
def test_lowercase_words_are_never_owners(sentence):
    assert local_action_items(sentence) == []


def test_keywords_still_ignore_case():
    [item] = local_action_items("Priya WILL prepare the benchmark report BY Friday.")
    assert (item["owner"], item["task"], item["deadline"]) == (
        "Priya", "Prepare the benchmark report", "By Friday",
    )


AGENDA = "Attendees: Priya Sharma (ML Engineer), David Chen (Lead, Backend)\n\nNext Steps: budget."


def owned_tasks(spoken, agenda=AGENDA):
    """Return (owner, task, deadline) for a recording that came with an agenda."""
    text = f"TRANSCRIPT:\n{spoken}\n\nSUPPORTING DOCUMENTATION:\n{agenda}"
    items = local_action_items(text)
    assert all(item["assignee"] == item["owner"] for item in items)
    return [(item["owner"], item["task"], item["deadline"]) for item in items]


@pytest.mark.parametrize("sentence", [
    "He will send the signed contract tomorrow.",  # "he" is also part of "Chen"
    "She must upload the recording by Friday.",
    "They will deliver the hardware by Monday.",
    "You will send the agenda before Monday.",
    "Everyone should review the draft minutes.",
    "These will be available on Monday morning.",
    "Monday will be a holiday for the team.",
    "Meeting will start at ten on Monday.",
    # "to" follows many ordinary words
    "Welcome to the weekly engineering sync.",
    "Need to finish the report by Friday.",
    "Happy to help with the migration.",
    "Monday to Friday the office is open.",
    "Please welcome Priya to the weekly engineering sync.",
    "I introduced Priya to David Chen on Monday.",
    "Priya to be confirmed as the presenter.",
    "Steps to reproduce the login bug.",  # "Next Steps:" looks like a speaker label
])
def test_words_that_are_not_a_person_get_no_task(sentence):
    assert owned_tasks(sentence) == []


@pytest.mark.parametrize("sentence, owner", [
    ("Priya will send the signed contract by Friday.", "Priya Sharma"),
    ("Priya Sharma will send the signed contract by Friday.", "Priya Sharma"),
    ("Priya to send the signed contract by Friday.", "Priya Sharma"),
    ("Ask Priya to send the signed contract by Friday.", "Priya Sharma"),
    ("Yes Priya will send the signed contract by Friday.", "Priya Sharma"),
    ("Welcome to the call and Priya will send the signed contract by Friday.", "Priya Sharma"),
    ("Sarah Chen will send the signed contract by Friday.", "Sarah Chen"),  # not David Chen
    ("Then Rahul will send the signed contract by Friday.", "Rahul"),  # not on the agenda
])
def test_owner_is_the_person_who_was_named(sentence, owner):
    assert owned_tasks(sentence) == [(owner, "Send the signed contract", "By Friday")]


@pytest.mark.parametrize("spoken, tasks", [
    ("Priya will prepare the slides and David will review the budget by Monday.", [
        ("Priya Sharma", "Prepare the slides", "None identified"),
        ("David Chen", "Review the budget", "By Monday"),
    ]),
    ("Priya will show the slides to Alex and David will review the budget by Monday.", [
        ("Priya Sharma", "Show the slides to Alex", "None identified"),
        ("David Chen", "Review the budget", "By Monday"),
    ]),
    ("- Priya to prepare the slides by Friday\n- David to review the budget by Monday", [
        ("Priya Sharma", "Prepare the slides", "By Friday"),
        ("David Chen", "Review the budget", "By Monday"),
    ]),
    ("1. Priya will prepare the slides by Friday\n2. David will review the budget by Monday", [
        ("Priya Sharma", "Prepare the slides", "By Friday"),
        ("David Chen", "Review the budget", "By Monday"),
    ]),
    ("Priya should update the timesheet. David should update the timesheet.", [
        ("Priya Sharma", "Update the timesheet", "None identified"),
        ("David Chen", "Update the timesheet", "None identified"),
    ]),
    ("Priya and David will prepare the slides by Monday.", [
        ("Priya Sharma and David Chen", "Prepare the slides", "By Monday"),
    ]),
])
def test_two_people_each_keep_their_own_task(spoken, tasks):
    assert owned_tasks(spoken) == tasks


@pytest.mark.parametrize("deadline", [
    "By Friday", "Before Thursday", "On Monday morning", "On or before Friday", "By next Tuesday",
    "By coming Friday", "On the following Monday", "By this evening", "By Tomorrow morning",
    "By the day after tomorrow",
    "By 15 January", "By the 15th of January", "By 15 January 2027", "On the 15th", "By 2027",
    "By January 15", "By Jan 5th", "By January 5, 2027", "By January 2027",
    "By 15/01/2027", "By 15/1", "By 15-01-2027", "By 15.01.27", "By 2027-01-15",
    "By 5 PM", "By 5:30 pm", "By 5.30 pm", "By 17:30", "By 5 o'clock", "By noon", "By midnight",
    "Before lunch", "By next week", "By early next month", "By late March", "By mid-January",
    "By the coming week", "By the weekend", "By the end of the week", "By end of day",
    "By the end of March", "By the first week of January", "By close of business",
    "By month end", "By year-end", "By EOD", "By EOW", "By EOM", "By COB", "By Q2",
    "By Friday at 5 PM", "By 5 PM on Friday", "By Friday, 15 January", "By Monday or Tuesday",
    # events
    "Before the client demo", "By the next review", "Before the final year project presentation",
    "By the end of the project", "Before Monday's meeting", "Before Tomorrow's team call",
    # no "by", "before" or "on"
    "Today", "Tomorrow", "Tonight", "Tomorrow evening", "Tomorrow by 5 PM", "This Friday",
    "Next week", "Next Friday at 10:30 am", "Later this week", "First thing tomorrow",
])
def test_dates_and_times_become_the_deadline(deadline):
    spoken = f"Priya will send the signed contract {deadline[0].lower()}{deadline[1:]}."
    assert owned_tasks(spoken) == [("Priya Sharma", "Send the signed contract", deadline)]


@pytest.mark.parametrize("task", [
    "Continue working on the login page", "Deliver the final build on time",
    "Reduce the page size by 50 percent", "Extend the free trial by two weeks",
    "Sort the results by date", "Send the invoice by email", "Focus on the second module",
    "Take notes on the call", "Check the logs before the server restarts",
    "Stop by the 2nd floor office", "Work on the March budget",
    "Improve the uptime by monitoring the logs", "Reduce the load by separating the queues",
    # the date describes something else
    "Prepare the agenda for tomorrow", "Prepare the timetable of next month",
    "Plan the next sprint", "Review tomorrow's agenda", "Keep the server up until next Monday",
    "Fix the bug reported on Monday", "Fix the bugs found today", "Share the work done this week",
    "Summarise the progress made this month", "Send the notes of the call held today",
    "Get the design approved by the class",
])
def test_other_words_stay_in_the_task(task):
    assert owned_tasks(f"Priya will {task[0].lower()}{task[1:]}.") == [
        ("Priya Sharma", task, "None identified"),
    ]


@pytest.mark.parametrize("spoken, tasks", [
    # A date in the middle is still shown, and the task stays whole
    ("Priya will send the draft by Friday so that we can review it.", [
        ("Priya Sharma", "Send the draft by Friday so that we can review it", "By Friday"),
    ]),
    ("Priya will send the slides by Monday and the report by Friday.", [
        ("Priya Sharma", "Send the slides by Monday and the report", "By Friday"),
    ]),
    ("Priya will send a draft by Monday and the rest by the end of the week for review.", [
        ("Priya Sharma", "Send a draft by Monday and the rest by the end of the week for review",
         "By the end of the week"),
    ]),
    # Lines of a PDF agenda wrap anywhere
    ("Priya will send the signed\ncontract by the end\nof the week.", [
        ("Priya Sharma", "Send the signed contract", "By the end of the week"),
    ]),
    # "tomorrow" is never in the past
    ("Priya will get the contract signed tomorrow.", [
        ("Priya Sharma", "Get the contract signed", "Tomorrow"),
    ]),
    # Capital letters are restored, and punctuation is not part of the task or date
    ("Priya will send the signed contract by friday!", [
        ("Priya Sharma", "Send the signed contract", "By Friday"),
    ]),
    ("Priya will send the signed contract, by 15 january", [
        ("Priya Sharma", "Send the signed contract", "By 15 January"),
    ]),
    # The last dot in "p.m." does not end a sentence, unless a new one follows
    ("Priya will send the signed contract by 5 p.m. on Friday. David will review the budget by "
     "6 p.m. Today the office is closed. Priya will update the timesheet by 7 p.m. Monday.", [
        ("Priya Sharma", "Send the signed contract", "By 5 p.m. on Friday"),
        ("David Chen", "Review the budget", "By 6 p.m."),
        ("Priya Sharma", "Update the timesheet", "By 7 p.m. Monday"),
    ]),
    # A short task counts when it has a date, but a single word is a fragment
    ("Priya will call Sam tomorrow.", [("Priya Sharma", "Call Sam", "Tomorrow")]),
    ("Priya will travel on Monday.", []),
])
def test_deadlines_in_longer_sentences(spoken, tasks):
    assert owned_tasks(spoken) == tasks


@pytest.mark.parametrize("spoken, task, deadline", [
    # Lists and further steps belong to the task
    ("send the report, the slides and the budget by Friday",
     "Send the report, the slides and the budget", "By Friday"),
    ("test the upload, fix the bugs, and deploy the new version tomorrow",
     "Test the upload, fix the bugs, and deploy the new version", "Tomorrow"),
    ("check the numbers, and let us know by Monday",
     "Check the numbers, and let us know", "By Monday"),
    ("fix the crash, and have it ready by Friday", "Fix the crash, and have it ready", "By Friday"),
    ("list the goals, the user needs, the tests we have, the trip in May, and the costs by Friday",
     "List the goals, the user needs, the tests we have, the trip in May, and the costs",
     "By Friday"),
    ("invite Sam, David and you by Friday", "Invite Sam, David and you", "By Friday"),
    ("send it to David and I by Friday", "Send it to David and I", "By Friday"),
    ("collect names, emails, etc. by Friday", "Collect names, emails, etc", "By Friday"),
    ("send the report, as well as the slides by Friday", "Send the report, as well as the slides",
     "By Friday"),
    # Words said in passing do not
    ("send the report by Friday, right?", "Send the report", "By Friday"),
    ("send the report by Friday, please", "Send the report", "By Friday"),
    ("send the report, as discussed, by Friday", "Send the report", "By Friday"),
    ("send the report, hopefully before the demo", "Send the report", "Before the demo"),
    ("book a room, preferably on the ground floor",
     "Book a room, preferably on the ground floor", None),
    ("send the report, and, I think, the slides", "Send the report, and the slides", None),
    # Conditions and corrections do
    ("call the hotel, and add a room, if needed", "Call the hotel, and add a room, if needed",
     None),
    ("present it on Friday, not Thursday", "Present it on Friday, not Thursday", "On Friday"),
    ("deploy it on Render, or on Railway if Render is down, by Friday",
     "Deploy it on Render, or on Railway if Render is down", "By Friday"),
    ("call the client, and say we need two more weeks",
     "Call the client, and say we need two more weeks", None),
    ("write down what I think we should change", "Write down what I think we should change", None),
    ("finish the draft, so...", "Finish the draft", None),
    ("call the bank today, no matter what", "Call the bank today, no matter what", "Today"),
    # "make sure that A, B and C are ready" is one task
    ("make sure that the slides, the demo, and the video are ready by Friday",
     "Make sure that the slides, the demo, and the video are ready", "By Friday"),
    ("make sure that David, Alex, and I have access by Friday",
     "Make sure that David, Alex, and I have access", "By Friday"),
    ("make sure the client has access by Friday", "Make sure the client has access", "By Friday"),
])
def test_commas_do_not_hide_a_task(spoken, task, deadline):
    assert owned_tasks(f"Priya will {spoken}") == [
        ("Priya Sharma", task, deadline or "None identified"),
    ]


@pytest.mark.parametrize("spoken, task, deadline", [
    ("send the report, and we will meet on Friday", "Send the report", None),
    ("send the report and we will meet on Friday", "Send the report", None),
    ("send the report by Friday, can you check it on Monday?", "Send the report", "By Friday"),
    ("send the report on Friday, does that work for everyone?", "Send the report", "On Friday"),
    ("send the report by January 5, 2027, what do you think?", "Send the report",
     "By January 5, 2027"),
    ("send the report, and tomorrow, we will review it", "Send the report", None),
    ("send the report, tomorrow we will review it", "Send the report", None),
    ("send the report, but we don't need it by Friday", "Send the report", None),
    ("send the report, this week, can you check it?", "Send the report", "This week"),
    ("send the report, let's move on to the budget", "Send the report", None),
    ("send the report, you have to sign it on Friday", "Send the report", None),
    ("send the report, there will be a call on Friday", "Send the report", None),
    ("explain the setup, so you might get mail on Friday", "Explain the setup", None),
    ("make sure that the hall is free, and we will meet on Friday",
     "Make sure that the hall is free", None),
    ("make sure that the hall is free and then we will meet on Friday",
     "Make sure that the hall is free", None),
    ("finish the draft by Monday, and once that is done, we will meet on Friday",
     "Finish the draft", "By Monday"),
    ("finish the draft, and besides that we have a call on Friday", "Finish the draft", None),
    ("finish the draft, and by then we will have a room",
     "Finish the draft, and by then we will have a room", None),
    # Whisper does not always write a full stop
    ("explain the setup again So you might get two files You have to sign them on Friday",
     "Explain the setup again", None),
])
def test_the_next_sentence_is_not_part_of_the_task(spoken, task, deadline):
    assert owned_tasks(f"Priya will {spoken}") == [
        ("Priya Sharma", task, deadline or "None identified"),
    ]


@pytest.mark.parametrize("task", [
    "Send the contract, if the client agrees by Friday",
    "If the client agrees by Friday, send the contract",
    "In case it rains on Saturday, book the hall",
    "Fix the crash, which blocks the demo on Monday",
    "Copy the files, so we can restore them on Monday",
    "Start the tests, but not before Monday",
    "Update the docs, not this week",
    "Update the tracker every day, starting on Monday",
    "Prepare a plan, in case it rains on Saturday",
    "Book a taxi, the guests land on Thursday",
    "Update the website, and the rest of the team will check it on Thursday",
    "Book the room, and the workshop starts on Monday",
    "Start the tests once the server is ready on Monday",
    "Send the invoice after we get the approval on Monday",
    "Prepare the slides, and David is on leave on Friday",
    "Call the vendor, they open on Monday",
    "Open the doors, everyone can come in on Monday",
    "Make sure that the slides are ready, and the client will review them on Monday",
    "Compile the report, so please send your input by Friday",
    "Update the wiki, please remind everyone on Friday",
    "Send the report, it was due on Monday",
    "Test the build, it will not be ready by Friday",
])
def test_dates_of_something_else_are_not_the_deadline(task):
    assert owned_tasks(f"Priya will {task[0].lower()}{task[1:]}.") == [
        ("Priya Sharma", task, "None identified"),
    ]


@pytest.mark.parametrize("spoken, task, deadline", [
    ("send the draft by Friday so that we can review it on Monday",
     "Send the draft by Friday so that we can review it on Monday", "By Friday"),
    ("call the vendor, and for safety ask Sam by Monday and the client will check it on Friday",
     "Call the vendor, and for safety ask Sam by Monday and the client will check it on Friday",
     "By Monday"),
    ("open the shop on Friday, unless it rains on Thursday",
     "Open the shop on Friday, unless it rains on Thursday", "On Friday"),
    ("update the page, but not the logo, by Monday", "Update the page, but not the logo",
     "By Monday"),
    # The date can also be in the reason
    ("send the report, we need it by Friday", "Send the report", "By Friday"),
    ("finish the slides, they must be ready before Monday",
     "Finish the slides, they must be ready before Monday", "Before Monday"),
    ("send the form, which is due on Friday", "Send the form, which is due on Friday", "On Friday"),
    ("fix the page so that the client can see it by Friday",
     "Fix the page so that the client can see it by Friday", "By Friday"),
])
def test_the_deadline_beside_other_dates(spoken, task, deadline):
    assert owned_tasks(f"Priya will {spoken}.") == [("Priya Sharma", task, deadline)]


@pytest.mark.parametrize("spoken, tasks", [
    ("So Priya, David and Alex will present the results, the charts and the demo.", [
        ("Priya Sharma, David Chen and Alex", "Present the results, the charts and the demo", None),
    ]),
    ("For the demo, Priya, David, and Alex will present the results.", [
        ("Priya Sharma, David Chen and Alex", "Present the results", None),
    ]),
    ("I think Priya, David and Alex will present the results.", [
        ("Priya Sharma, David Chen and Alex", "Present the results", None),
    ]),
    # Priya is thanked, not asked
    ("Thanks Priya, David and Alex will present the results.", [
        ("David Chen and Alex", "Present the results", None),
    ]),
    ("Thanks, Priya, David and Alex will present the results.", [
        ("David Chen and Alex", "Present the results", None),
    ]),
    ("Thanks Priya, David, and Alex will present the results.", [
        ("Alex", "Present the results", None),
    ]),
    ("Great work, Priya, and David will present the results.", [
        ("David Chen", "Present the results", None),
    ]),
    ("Thank you Priya, and David will present the results.", [
        ("David Chen", "Present the results", None),
    ]),
    ("Priya will prepare the slides, David and Alex will present them.", [
        ("Priya Sharma", "Prepare the slides", None), ("David Chen and Alex", "Present them", None),
    ]),
    ("Priya will call Sam, Maria and Tom and David will take notes.", [
        ("Priya Sharma", "Call Sam, Maria and Tom", None), ("David Chen", "Take notes", None),
    ]),
    ("Priya will finish the draft, hopefully by Friday and David will print the copies.", [
        ("Priya Sharma", "Finish the draft", "By Friday"), ("David Chen", "Print the copies", None),
    ]),
    ("Priya will finish the draft, maybe on Friday David will print the copies.", [
        ("Priya Sharma", "Finish the draft", None), ("David Chen", "Print the copies", "On Friday"),
    ]),
    ("Priya will finish the draft, I think before the demo, David will print the copies.", [
        ("Priya Sharma", "Finish the draft", "Before the demo"),
        ("David Chen", "Print the copies", None),
    ]),
    # This could still be part of the task
    ("Priya will look for a hall, and for a caterer, David will print the posters.", [
        ("Priya Sharma", "Look for a hall, and for a caterer", None),
        ("David Chen", "Print the posters", None),
    ]),
    ("Priya will push the changes, and ask David to review them by Friday.", [
        ("Priya Sharma", "Push the changes, and ask David to review them", "By Friday"),
    ]),
    # Words between the name and "will"
    ("Priya, our designer, will update the logo by Friday.", [
        ("Priya Sharma", "Update the logo", "By Friday"),
    ]),
    ("Priya, together with David, will plan the workshop.", [
        ("Priya Sharma", "Together with David, plan the workshop", None),
    ]),
    ("Priya, the new version, will it be ready on Friday?", []),
    ("Priya will, I think, send the report by Friday.", [
        ("Priya Sharma", "Send the report", "By Friday"),
    ]),
    # The dot of a title does not end a sentence
    ("Priya will get the forms from Dr. Mehta, and Prof. Rao, our guide, will sign them.", [
        ("Priya Sharma", "Get the forms from Dr. Mehta", None), ("Prof. Rao", "Sign them", None),
    ]),
    ("Priya will talk to Mrs. Rao. She will be here on Monday.", [
        ("Priya Sharma", "Talk to Mrs. Rao", None),
    ]),
    ("Priya will bring cables, adapters, etc. The room opens on Friday.", [
        ("Priya Sharma", "Bring cables, adapters, etc", None),
    ]),
    # A date before the name
    ("By Friday, Priya will send the report, the slides and the budget.", [
        ("Priya Sharma", "Send the report, the slides and the budget", "By Friday"),
    ]),
    ("Tomorrow David will call the vendor, and next week Priya will visit them.", [
        ("David Chen", "Call the vendor", "Tomorrow"), ("Priya Sharma", "Visit them", "Next week"),
    ]),
    ("By Friday, Priya will finish the draft, and David will proofread it.", [
        ("Priya Sharma", "Finish the draft", "By Friday"), ("David Chen", "Proofread it", None),
    ]),
    ("Priya will finish the draft, and hopefully on Friday David will print the copies.", [
        ("Priya Sharma", "Finish the draft", None), ("David Chen", "Print the copies", "On Friday"),
    ]),
    ("Hopefully by Friday, Priya will finish the draft.", [
        ("Priya Sharma", "Finish the draft", "By Friday"),
    ]),
    ("Priya will finish the draft, and on Friday I think David will print the copies.", [
        ("Priya Sharma", "Finish the draft", None), ("David Chen", "Print the copies", "On Friday"),
    ]),
    ("The draft is done, tomorrow Priya will send it to the client.", [
        ("Priya Sharma", "Send it to the client", "Tomorrow"),
    ]),
    ("The draft is done, \nby Friday  Priya will send it to the client.", [
        ("Priya Sharma", "Send it to the client", "By Friday"),
    ]),
    ("We meet on Friday, Priya will bring the slides.", [
        ("Priya Sharma", "Bring the slides", None),
    ]),
    # A statement is no task, but it ends the task before it
    ("David will fix the login page, and Priya will be on leave on Friday.", [
        ("David Chen", "Fix the login page", None),
    ]),
])
def test_owners_in_sentences_with_commas(spoken, tasks):
    assert owned_tasks(spoken) == [
        (owner, task, deadline or "None identified") for owner, task, deadline in tasks
    ]


@pytest.mark.parametrize("link", [
    ", and", " and", ", so", " so", ", and so", ", and then", " and then", ", but then", ", or",
    ", and also", ", also", ", while", ", and while", ", whereas", ", because", " because",
    ", after that", ", and after that", ", meanwhile", ", and in the meantime", ", and finally",
    ", and maybe", ", and of course", ", and I think", ", okay, so", ", and as discussed", ", plus",
    ", which means", ", and that means that", ", so that", ", and, if needed,",
    ", and once that is done", " and when that is done,", ", and from there", ", and by then",
    ", and this time", ", and only",
])
def test_words_before_the_next_name_belong_to_nobody(link):
    spoken = f"Priya will finish the draft on Monday{link} David will print the copies."
    assert owned_tasks(spoken) == [
        ("Priya Sharma", "Finish the draft", "On Monday"),
        ("David Chen", "Print the copies", "None identified"),
    ]


@pytest.mark.parametrize("task", [
    "Finish the draft by then", "Wait a while", "Wait there until then", "Remind them to do so",
    "Print ten copies or so", "Explain the setup again", "Move the desk here",
])
def test_the_same_words_at_the_end_of_a_task(task):
    spoken = f"Priya will {task[0].lower()}{task[1:]}"
    assert owned_tasks(f"{spoken}.")[0][1] == task
    assert owned_tasks(f"{spoken} and David will print the copies.")[0][1] == task


@pytest.mark.parametrize("subject", [
    "we will meet", "the client will check it", "can you print it",
])
@pytest.mark.parametrize("link", [
    " and then", ", so", ", and after that", ", meanwhile", ", in the meantime", ", and maybe",
    " maybe", " I think", ", and of course", ", which means", ", and eventually",
    ", and for the demo", ", and to do that", ", and once that is done", ", once it is ready,",
])
def test_words_before_another_subject_bring_no_deadline(link, subject):
    spoken = f"Priya will finish the draft{link} {subject} on Friday."
    [(owner, task, deadline)] = owned_tasks(spoken)
    assert owner == "Priya Sharma" and task.startswith("Finish the draft")
    assert deadline == "None identified"


def test_a_title_does_not_hide_the_full_name():
    agenda = "Attendees: Anil Mehta, Priya Sharma"
    assert owned_tasks("Dr. Mehta to approve the budget, the plan and the poster.", agenda) == [
        ("Anil Mehta", "Approve the budget, the plan and the poster", "None identified"),
    ]


@pytest.mark.parametrize("spoken", [
    "Priya will be on leave on Friday, so we need a replacement.",
    "Priya will be on leave until next Monday.",
    "Priya will also be a bit late, the train is delayed.",
    "Priya will be travelling on Wednesday, so there is no meeting.",
    "Priya will not attend the meeting, she is travelling.",
    "Priya will never agree to that, trust me.",
    "Priya will need the slides, the notes and the login by Monday.",
    "Priya will probably know the answer, let's ask her.",
    "Priya should be done by Friday, hopefully.",
    "Priya will, I hope.",
    "If Priya needs to leave early, we can stop at five.",
    "Before Priya needs to leave early, let's review the budget.",
    "As Priya will explain later, the budget is fixed.",
    "This is what Priya will present to the client on Friday, right?",
])
def test_statements_are_not_tasks(spoken):
    assert owned_tasks(spoken) == []


@pytest.mark.parametrize("spoken", [
    "will be fully responsible for the budget, the catering and the posters",
    "will be in charge of the tests, the builds and the release",
    "will be the moderator, the timekeeper and the contact person",
    "will be presenting the results, the charts and the demo",
    "will be there to help with the setup, the food and the drinks",
    "will need to update the docs, the tests and the guide",
    "will be ready to present the demo, the poster and the video",
    "will be able to check the lights, the sound and the camera",
    "will be on call for the client, the vendor and the team",
    "will be assigned to the login page, the search and the export",
    "must not share the link, the password or the recording",
])
def test_duties_are_tasks(spoken):
    task = spoken.split(" ", 1)[1]
    assert owned_tasks(f"Priya {spoken}.") == [
        ("Priya Sharma", task[0].upper() + task[1:], "None identified"),
    ]


def test_very_long_tasks_end_at_a_whole_word():
    chapters = ", ".join(f"chapter {number}" for number in range(100, 130))
    [(_, task, deadline)] = owned_tasks(f"Priya will correct {chapters} by Friday.")
    assert 180 < len(task) <= 200 and deadline == "By Friday"
    assert task.endswith(" …") and set(task[:-2].split()) <= set(f"Correct {chapters}".split())


@pytest.mark.parametrize("words", [
    " and then" * 2000, ", and" * 4000, " so" * 7000, " David, Alex," * 1500, " " * 20_000,
    ", ask David to check it" * 900, " make sure that the slides, the" * 600,
    ". Priya will send it, and on Friday we" * 500,
], ids=lambda words: words[:20].strip() or "spaces")
def test_odd_input_does_not_block_the_server(words):
    # A slow pattern would freeze every other request. This takes far less than a second.
    start = time.perf_counter()
    find_assignments(f"Priya will send it{words}x", ["Priya", "David"])
    assert time.perf_counter() - start < 5


def test_names_and_abbreviations_keep_their_capital_letters():
    result = run_local_ml_pipeline(
        "Priya will send the PDF to Alex. We decided to keep SQLite for the London demo.",
        {"duration_seconds": 60.0},
        transcript_segments=[{"start": 0.0, "end": 5.0, "text": "welcome to the SQLite review"}],
        document_structure={"full_text": "Attendees: Priya Sharma"},
    )
    assert [item["task"] for item in result["action_items"]] == ["Send the PDF to Alex"]
    assert [d["decision"] for d in result["decisions"]] == ["Keep SQLite for the London demo"]
    assert result["important_moments"][0]["title"] == "Welcome to the SQLite review"


@pytest.mark.parametrize("agenda, sentence, owner", [
    ("Attendees:\n- Priya Sharma (ML Engineer)\n- David Chen - Backend", "David to", "David Chen"),
    ("Attendees:\nPriya Sharma <priya@example.com>\nDavid Chen\nTopic: budget", "Priya to",
     "Priya Sharma"),
    ("Weekly sync. Participants: Priya Sharma; David Chen and Alex Rivera", "Alex to",
     "Alex Rivera"),
    ("Attendees: Priya Sharma, Priya Nair", "Priya will", "Priya"),  # never guess which one
    ("Attendees: Priya Sharma, Priya Nair", "Priya Nair will", "Priya Nair"),
    ("Attendees: Ramesh Iyer, David Chen", "Ram will", "Ram"),  # not Ramesh
    ("Attendees: Ronald McDonald, Maria D'Souza", "McDonald will", "Ronald McDonald"),
    ("Attendees: Ronald McDonald, Maria D'Souza", "Maria D'Souza will", "Maria D'Souza"),
    ("Attendees: José Pinto, Anne-Marie Roy", "José will", "José Pinto"),
    ("Attendees: José Pinto, Anne-Marie Roy", "Anne-Marie will", "Anne-Marie Roy"),
    ("Attendees: Priya Sharma, David Chen. Budget review starts at ten.", "David will", "David"),
    ("Agenda: budget", "Priya will", "Priya"),  # nobody is listed
])
def test_names_are_completed_from_the_attendee_list(agenda, sentence, owner):
    assert owned_tasks(f"{sentence} send the signed contract by Friday.", agenda) == [
        (owner, "Send the signed contract", "By Friday"),
    ]


def test_speaker_labels_also_complete_names():
    spoken = (
        "Alex Rivera: Good morning.\nPriya Sharma: Good morning all.\nThank you.\n"
        "David Chen: Morning.\nAlex Rivera: David to send the signed contract by Friday."
    )
    assert owned_tasks(spoken, "Agenda: budget") == [
        ("David Chen", "Send the signed contract", "By Friday"),
    ]


@pytest.mark.parametrize("raw, owner, deadline", [
    ({"owner": "Priya Sharma", "deadline": "Friday"}, "Priya Sharma", "Friday"),
    ({"assignee": "David Chen", "due_date": "Monday"}, "David Chen", "Monday"),
    ({"owner": None, "deadline": "None"}, "None identified", "None identified"),
    ({}, "None identified", "None identified"),
])
def test_llm_tasks_get_both_field_pairs(raw, owner, deadline):
    result = sanitize_llm_intelligence_result(
        {"action_items": [{"task": "Send the report", **raw}]}, session_type="business_meeting",
    )
    [item] = result["action_items"]
    assert (item["owner"], item["assignee"]) == (owner, owner)
    assert (item["deadline"], item["due_date"]) == (deadline, deadline)
