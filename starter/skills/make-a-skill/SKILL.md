---
name: make-a-skill
description: Turning a way of working that the user repeats, or explains to you, into a new skill for VOSA.
---

A skill is a short text that VOSA reads before a task it fits. The description is always in the model's mind, the text only when it is used.

1. Ask at most two questions, only if you cannot tell: when should it be used, and what does a good result look like?
2. Write
   - **Name**: two or three words with hyphens.
   - **When to use it**: one sentence that names the task the way the user would ask for it. This sentence alone decides whether the skill is found.
   - **Instructions**: numbered steps as orders, at most 40 lines. Only what a clever person would get wrong without it. Numbers instead of "short" or "some". One small example of the result where the form matters. The last step checks the result.
3. Test it in your head with two real requests of the user: would the sentence match, and would the steps lead to what they wanted?
4. Show all three parts in the chat. The user puts them in with Settings, Skills and plugins, New skill. For one project only, write the file `.vosa/skills/<name>/SKILL.md` in its folder:

```
---
name: <name>
description: <when to use it>
---

<instructions>
```
