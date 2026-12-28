# How the Water Watch agent works (v9.6)

**In one line:** the agent wakes up on a timer, checks every city, works out what needs attention, writes proposals, and then waits for a person. It never publishes, sends or changes anything by itself, except one short nudge to staff.

## 1. Is it continuous?
No. It is a **scheduled loop with event triggers**, not a process that thinks all the time.

| Question | Answer |
|---|---|
| How often does it wake up? | Every poll cycle of the server (`AQUA_POLL_SECONDS`, default 20 minutes). Each background job has its own loop, so a slow data download cannot delay it. |
| How often does it do a full analysis? | At most once every `AQUA_AGENT_HOURS` (default 6 hours), **or** immediately when a new reservoir reading arrives after its last run (trigger "event"). A person can also press "Run now" (trigger "manual"). |
| What happens between runs? | Nothing. It is idle. All its memory is in the database (last state of each city, proposals, predictions), so a restart loses nothing. |
| When does it NOT run? | When the server is off or asleep (some free hosts sleep idle apps), when `AQUA_AGENT_SCHEDULE=0`, when the kill switch is OFF, or while another run is still in progress. |

## 2. One run, step by step
1. **Housekeeping.** Pending proposals older than `AQUA_AGENT_EXPIRE_DAYS` (5) are marked *expired*. Nobody is left with an old question.
2. **Observe** each city (the "latest level" case): days to failure, alert level (NORMAL 60+, WATCH 30-59, HIGH RISK 14-29, CRITICAL under 14), reservoir level and where it came from.
3. **Compare with the last run** (stored per city): the agent notes if the reservoir fell 3 or more points, or the alert level rose.
4. **Skip** cities that are NORMAL and unchanged. The trace says so.
5. **Investigate** the rest with the same read-only tools as the AI Analyst: model trust, sensitivity (which input to verify first), deadlines (latest start of each remedy).
6. **Decide** with fixed rules (never the language model):

| Condition | Proposal | Not repeated for |
|---|---|---|
| Alert level WATCH or worse | Public advisory (English, plus a Telugu draft) | 48 h |
| HIGH RISK or CRITICAL | Staff alert (internal message) | 12 h |
| A remedy's latest start is within 7 days | Action to start (goes into the action tracker if approved) | 7 days |
| Latest reservoir reading older than `AQUA_AGENT_STALE_DAYS` (10) | Data refresh task | 72 h |
| WATCH or worse and no brief in 7 days | Weekly brief | 7 days |

7. **Cap and sort.** At most `AQUA_AGENT_MAX_PROPOSALS` (12) per run, most serious first.
8. **Log a prediction** per city (level and predicted days), due in `AQUA_AGENT_CHECK_DAYS` (14).
9. **Nudge staff** if any HIGH RISK/CRITICAL proposal is waiting: one short message to the configured staff recipients, at most once per 2 hours (`AQUA_AGENT_NOTIFY=0` turns it off). It publishes nothing.
10. **Write the analyst note.** Rules text by default; with `ANTHROPIC_API_KEY` an AI model writes 3 sentences instead. The model never creates or approves proposals.
11. **Save** the run, its full trace and its proposals.

## 3. The human step
An officer (or above) opens **AI Agent > Water Watch**, reads each proposal and presses **Approve** or **Reject** (with an optional note). Only approval triggers an action, and only these five exist:

| Kind | What approval does |
|---|---|
| Public advisory | Puts the text on the public notice board (`/api/public/notices`) for `AQUA_NOTICE_DAYS` (7) |
| Staff alert | Sends the message through the configured alert channel (a dry run if none is set); at most 5 per hour |
| Action to start | Adds the remedy to the action tracker with its lead time |
| Data refresh | Records a task for the data team |
| Weekly brief | Files the brief |

Anything else is refused. A proposal can be decided only once (a second attempt gets a "409 already decided").

## 4. Checking the agent afterwards
When a prediction's due date arrives, the agent finds the real reservoir reading closest to that date (within 7 days), recalculates what the model expected from the starting level, and records the error in percentage points: **CLOSE** (within 3), **MODEL TOO PESSIMISTIC** or **MODEL TOO OPTIMISTIC**. With no reading within 7 days of the due date it closes as **NO DATA**. The scoreboard fills only as real readings accumulate.

## 5. Safety rules
Read-only tools; fixed allow-list of actions; human approval for everything public; kill switch (admin); full trace of every run; one run at a time; rate limits; every approval, rejection and run is in the audit log; every output says the model is not yet validated while that is true.

## 6. Example timeline
- **Mon 09:00** server starts, first cycle: no previous run, so the agent runs. Nellore is WATCH (37 days). It proposes an advisory and a weekly brief. Nothing goes out.
- **Mon 09:30** an officer approves the advisory. It appears on the public notice board. The brief is read and filed.
- **Mon 15:00** six hours later the agent runs again. Nellore is unchanged, so duplicates are skipped and nothing new is proposed.
- **Wed 11:00** a new reservoir reading arrives and shows Tirupati at 12%. The agent runs at once (event). It proposes an advisory, a staff alert and a brief, and sends one nudge to staff. Nobody publishes anything yet.
- **Wed 11:20** the officer approves the staff alert (sent) and the advisory (published).
- **Wed + 14 days** the prediction made on Wednesday is checked against the next real reading and scored.

## 7. Honest limits
The rules are simple thresholds; the model behind the numbers is not yet validated; proposals are only as good as the data (most cities still use estimated pools); the Telugu text is a draft; the scoreboard is empty until live readings accumulate; and the AI-note path has been tested only with a stand-in for the API.
