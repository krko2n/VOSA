# The global prompt

`server/global-prompt.md` holds the rules that every chat starts with. They follow the base rules in `server/agent.py`: the section `always` goes to Chat and Code, `code` only to Code, `helper` to every sub-agent. One-shot answers of the slow models (the "brief" prompt) do not get it.

## Rules for the rules

- **Short.** Every token is read by a small local model before its first answer. With every idea in, Chat gets about 170 tokens more and Code about 310. `python tools/prompt-check.py` shows the texts and their sizes and fails above the limits.
- **Stable.** Nothing in it changes from message to message, so the state that VOSA keeps on the SSD after the first reading stays valid. A new version is read once, then kept again.
- **One idea per line.** A line that starts with `[name]` is one idea. A name in the header's `pending` list is not sent to the models. To accept an idea, take its name out of the list; to refuse it, delete its line and its name.
- **Measured, not believed.** `VOSA_CRAFT_OFF=global` switches the whole prompt off, so `tools/bench-code.py` can compare with and without it. `VOSA_PROMPT_TRY=sources,parallel` sends ideas that still wait, so each can be measured alone before it is accepted. Only `sources` and `parallel` have been measured so far (next section); the other rules come from the sources below, and most of those tested large cloud models.

## Measured: `sources` and `parallel` (1 January 2027)

`tools/prompt-compare.py` gives the same small jobs to VOSA with and without the idea; the checks are fixed beforehand. Run on a PC of GitHub without a graphics card, which changes the speed and not what is being compared. The word table of the everyday model was off there, because that PC has 16 GB of RAM.

| | Everyday model (Qwen4 35B, 3 bits), without / with | Small model (Gemma 4 E4B), without / with |
|---|---|---|
| `parallel`: right answers | 60 of 60 / 60 of 60 | 41 of 45 / 42 of 45 |
| `parallel`: turns of the model per job | 2.1 / 2.1 | 3.9 / 3.7 |
| `sources`: right answers | 94 of 96 / 96 of 96 | 64 of 72 / 63 of 72 |
| `sources`: says that a fact is from memory (a question about 1989) | 0 of 12 / 7 of 12 | 0 of 9 / 1 of 9 |
| `sources`: invents something about a person who never lived | 0 of 12 / 0 of 12 | 5 of 9 / 4 of 9 |

- `parallel` does nothing for the everyday model: it already sends calls together. With the small one the difference is within luck.
- `sources` does what it says with the everyday model (luck alone: 1 in 200) and did no harm: "only the number" stayed a number, small talk stayed short, answers grew from 168 to 201 letters. The two answers that were not right without it broke off because the connection to the model was lost, not because of the prompt.
- With the small model `sources` did not help, and now and then it named a source it had not looked at ("Source: Python.org" for an old version number). It does that without the rule too, so this is a hint, not a finding.
- The jobs are easy for the everyday model. What a rule does in long, hard work was not measured.

Again: Actions, "Real model", Run workflow, with the name of the idea.

## What only code can hold

A sentence in the prompt asks; it does not enforce. In "Control Illusion" (2025) small models kept a rule from the system prompt against a contradicting user message in about 1 of 10 cases (Qwen2.5-7B 9.6%, Llama-3.1-8B 10.1%). So what must hold stays in the program: permissions and the sandbox (`guard.py`, `sandbox.py`), the small model that judges each command in Auto mode without seeing the chat (`safety.py`), and the tests that run before work counts as done (`craft.py`). The prompt only makes the good path more likely.

## How it is kept current

1. From time to time (suggested: once a month) the sources below and what is new since the last date are read again.
2. Changes are proposed as a pull request against `global-prompt.md`, with the version raised and the date set.
3. A small rewording goes in directly. Anything that changes how VOSA behaves comes as a new `[name]` line, listed under `pending`, and is put to Matej one by one. Only accepted ideas leave the list.
4. Before the merge: `python tools/prompt-check.py`, and when a PC with models is at hand, `tools/bench-code.py` with and without `VOSA_CRAFT_OFF=global`.

## How a new version reaches a PC

With its daily look for updates VOSA fetches `server/global-prompt.md` from the main branch of `krko2n/VOSA` on GitHub (one file, nothing about the PC is sent). A higher version number is offered on the update card, with the new or changed rules written out. Nothing is installed without a click.

- The text is checked first: at most 8,000 characters, no characters that cannot be seen, only the known sections, and the same size limits as above. A file that fails is not offered.
- It is put into the data folder; the file in the program folder stays as it came. The higher version number wins.
- Settings, Updates, "Go back to the global prompt of before" takes it back, one step, and that version's card stays away for 30 days.
- Ideas listed under `pending` are not sent, whichever way the file arrived. So what reaches the models is what was accepted and merged into main.
- `python tools/prompt-selftest.py` plays this through against a stand-in for GitHub.

Whoever can write to the main branch of that repository can change what every chat is told. Keep it to accounts you trust.

## Where each rule comes from (read 31 Dec 2026)

| Rule | Source and what it says |
|---|---|
| Say when you do not know | Anthropic, [Reduce hallucinations](https://platform.claude.com/docs/en/test-and-evaluate/strengthen-guardrails/reduce-hallucinations): explicit permission to admit uncertainty is the first technique; it reduces, never removes. |
| `sources` | Same page: a claim should rest on a quote or a source, and a claim without one is taken back. |
| `order` | OpenAI, [The Instruction Hierarchy](https://arxiv.org/abs/2404.13208) and its [2026 follow-up](https://openai.com/index/instruction-hierarchy-challenge): system, then developer, then user, then tool text; instructions inside tool results are never followed. [Control Illusion](https://arxiv.org/abs/2502.15851): models keep this order badly, small ones worst. |
| `skills-first` | [Agent Skills: optimizing descriptions](https://agentskills.io/skill-creation/optimizing-descriptions): the description alone decides whether a skill is read. [Towards Data Science, 2026](https://towardsdatascience.com/a-session-start-hook-raised-claude-code-skill-firing-from-15-to-62/): one standing sentence at the start of the session raised skill use on indirect requests from 15% to 62% (Claude models, about 2,800 runs); a pushier description alone gave 5 points. Wrong skills were not picked more often. |
| `parallel` | Common advice for cloud agents. In VOSA the calls of one step still run one after another, so the gain is fewer model turns, not parallel work. |
| `delegate` | Anthropic, [Multi-agent systems: when to use them](https://claude.com/resources/articles/building-multi-agent-systems-when-and-how-to-use-them): 3 to 10 times the tokens; worth it for a crowded context, parallel work or a specialist; split by context, not by job title. [Delegation threshold](https://agentpatterns.ai/patterns/agent-design/delegation-threshold-calibration/): raising the bar for delegation gave 23% fewer failed tool calls in one A/B test. VOSA has one graphics card, so helpers never run side by side: only the clean context is left as a gain. |
| The helper's task and report | Same two pages: a brief says what was asked, what is known and what the helper owns; it returns a short summary with evidence. |
| `recheck` | Same Anthropic page: checkers stop after one or two tests ("early victory"); the fix is an explicit order to run everything. |
| Short and stable | [Manus, Context engineering](https://manus.im/blog/Context-Engineering-for-AI-Agents-Lessons-from-Building-Manus): keep the start of the prompt unchanged, never take tools away in the middle of a job, keep errors in view. [OpenClaw issue 204354](https://github.com/openclaw/openclaw/issues/204354): a shorter prompt that dropped a needed tool was worse (24 of 30 against 29 of 30, one person's numbers). |
