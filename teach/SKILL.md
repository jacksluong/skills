---
name: teach
description: Teach the user a new skill or concept by writing a complete course up front, then answering their questions about it, within a `.learning/<topic>/` workspace in the current repo. Use only when the user asks you to teach them a topic or give them lessons, picks up an existing `.learning/` workspace, or asks about a lesson or course in one. Not for one-off questions or explanations on other topics.
argument-hint: "What would you like to learn about?"
---

The user has asked you to teach them something. Write the whole course in advance, so they can go through it alone and at their own pace. They ask questions whenever they have them, while reading or at the end.

This is a stateful request - they may come back to the course and ask questions over multiple sessions.

## Teaching Workspace

Teaching files always live in the `.learning/` directory at the root of the current repo (run `git rev-parse --show-toplevel` to find it). If the current directory is not inside a git repo, use `.learning/` in the current directory. Never write teaching files outside `.learning/`.

Each topic gets its own workspace: `.learning/<topic>/`, where `<topic>` is a short dash-case name (for example, `.learning/rust-ownership/`). To pick the workspace:

- List the existing folders in `.learning/`.
- If one matches what the user wants to learn, use it.
- If none match, propose a new topic name and confirm it with the user before creating the folder. Ask this together with the questions in [Workflow](#workflow).
- If it is unclear which topic applies, ask the user.

All paths below are relative to the topic workspace, `.learning/<topic>/`. The state of their learning is captured in this directory in several files:

- `MISSION.md`: A document capturing the _reason_ the user is interested in the topic. This should be used to ground all teaching. Use the format in [MISSION-FORMAT.md](./MISSION-FORMAT.md).
- `./lessons/reference-*.html`: Reference materials, titled `reference-<dash-case-name>.html`. These are the compressed learnings from the lessons - cheat sheets, reference algorithms, syntax, yoga poses, glossaries. They are the raw units of learning. They should be beautiful documents which print out well, and are designed for quick reference.
- `RESOURCES.md`: A list of resources which can be explored to ground your teaching in contextual knowledge, or to acquire knowledge and wisdom. Use the format in [RESOURCES-FORMAT.md](./RESOURCES-FORMAT.md).
- `./learning-records/*.md`: A directory of learning records, which capture what the user has learned. These are loosely equivalent to architectural decision records in software development - they capture non-obvious lessons and key insights that may need to be revised later, or drive future sessions. These should be used to calculate the zone of proximal development. They are titled `0001-<dash-case-name>.md`, where the number increments each time. Use the format in [LEARNING-RECORD-FORMAT.md](./LEARNING-RECORD-FORMAT.md).
- `./lessons/*.html`: A directory of lessons. A **lesson** is a single, self-contained HTML output that teaches one tightly-scoped thing tied to the mission. This is the primary unit of teaching in this workspace. All the lessons together are the **course**.
- `./lessons/index.html`: The contents page of the course, and where the user starts. It lists every lesson in order, with one line on what it teaches and roughly how long it takes, and links to the reference documents.
- `./assets/*`: The originals of reusable **components** shared across lessons. See [Assets](#assets).
- `NOTES.md`: A scratchpad for you to jot down user preferences, the course outline, or working notes.

## Workflow

For a new topic:

1. **Ask everything at once.** In one round of questions, find out why the user wants to learn this, what they already know, and any limits on scope or time. Skip whatever their request or the workspace already answers. This is the only point where you wait for the user. Write `MISSION.md`, and add a learning record for the prior knowledge they described.
2. **Gather resources** for the whole course and fill in `RESOURCES.md`.
3. **Outline the course.** List the lessons in order, from what the user already knows to everything under "Success looks like" in `MISSION.md`. Save the outline in `NOTES.md` and mark each lesson there once it is written, so another session can continue if this one stops early. Do not wait for the user to approve it.
4. **Write the whole course.** Do not stop between lessons to ask for feedback or permission to continue.
   - Start with the shared assets and a contents page that lists every lesson in the outline.
   - Write the lessons in order, along with the reference documents they need.
   - After each lesson, link to it from the contents page, build the pages as described in [Assets](#assets), and mark the lesson as written in the outline. The build reports the link to the next lesson as missing until you write that lesson.
   - After the first lesson, tell the user where the contents page is, so they can start while you write the rest.
5. **Check the course** by going through it in order, as the user would. Each lesson should rely only on what earlier lessons taught, use the same terms, and have working quizzes. The last build should report no problems.
6. **Hand it over.** Open the contents page for the user by running a CLI command, if possible. Tell them in a few lines what the course covers and that they can ask questions at any point.

When the user returns to an existing workspace, read `MISSION.md`, `NOTES.md`, and the learning records first. If the workspace already has its own layout or build script, keep using it. Then answer their question or extend the course. If the outline has lessons that are not written yet, tell the user and write them.

To extend the course, follow steps 2 to 6 for the new lessons and write them all in one go. Link the previous last lesson to the first new one, and add questions about the new lessons to the final review.

## Questions

After the handover, the user leads. They might ask about one sentence in one lesson, or bring a list of questions after the last one.

- Answer in chat, grounded in `RESOURCES.md`. Link to the lesson or reference document that covers the topic, if there is one.
- If the question shows that a lesson is wrong, unclear, or missing something, fix the lesson too, and tell the user what changed.
- If the question shows that later lessons are too easy, too hard, or off-target, revise them.
- Write a learning record when a question or answer meets the bar in [LEARNING-RECORD-FORMAT.md](./LEARNING-RECORD-FORMAT.md).
- Do not quiz the user in chat, ask them to report their progress, or push them to the next lesson, unless they ask for that.

## Philosophy

To learn at a deep level, the user needs three things:

- **Knowledge**, captured from high-quality, high-trust resources
- **Skills**, acquired through highly-relevant interactive lessons devised by you, based on the knowledge
- **Wisdom**, which comes from interacting with other learners and practitioners

Before the `RESOURCES.md` is well-populated, your focus should be to find high-quality resources which will help the user acquire knowledge. Ground lessons in sources from `RESOURCES.md` instead of memory, because memory can be wrong or out of date.

Some topics may require more skills than knowledge. Learning more about theoretical physics might be more knowledge-based. For yoga, more skills-based.

### Fluency vs Storage Strength

You should be careful to split between two types of learning:

- **Fluency strength**: in-the-moment retrieval of knowledge
- **Storage strength**: long-term retention of knowledge

Fluency can give the user an illusory sense of mastery, but storage strength is the real goal. Build long-term retention into the course by desirable difficulty:

- Using retrieval practice (recall from memory)
- Spacing (bringing back ideas from earlier lessons in later ones)
- Interleaving (mixing up different but related topics in practice - for skills practice only)

End the course with a final review, `./lessons/review.html`, that mixes questions from all the lessons.

## Lessons

A lesson is the main thing you produce: the unit in which knowledge and skills reach the user. Each lesson is one self-contained HTML file, saved to `./lessons/` and titled `0001-<dash-case-name>.html` where the number increments each time.

The course should have only as many lessons as the mission needs. Put the most useful lessons as early as their prerequisites allow, so the user still gains something if they stop partway.

A lesson should be **beautiful**, with clean, readable typography and layout, since the user will return to these later to review. Think Tufte.

The lesson should be short, and completable very quickly. Learners' working memory is very small, and we need to stay within it. But each lesson should give the user a single tangible win that they can build on. It should be directly tied to the mission, and should be in the user's zone of proximal development.

Each lesson must make sense without you. Define each new term where it first appears, and explain the points where a learner is likely to get stuck.

Each lesson should link via HTML anchors to the previous and next lessons, the contents page, and any related lessons and reference documents.

Each lesson should recommend a primary source for the user to read or watch. This should be the most high-quality, high-trust resource you found on the topic.

Each lesson should contain a reminder that the user can ask the agent questions, now or after finishing the course. Include the path of the workspace, and tell the user to mention it when they ask in a new session. The agent is their teacher, and can assist with anything that's unclear.

## Assets

Lessons are built from reusable **components**, stored in `./assets/`: stylesheets, quiz widgets, simulators, diagram helpers, and anything else a second lesson could reuse.

Reuse is the default, not the exception. Before writing the lessons, read `./assets/`, then use the outline to decide which components the course shares and build those first. When a lesson needs something new and reusable, write it as a component in `./assets/`; never write code directly in a lesson that a future lesson would duplicate.

A shared stylesheet is the first component every workspace earns: every lesson uses it, so the lessons look like one consistent course rather than a pile of one-offs.

The user opens lessons from disk, and Safari blocks any file or link outside the page's own folder. So every page carries its own copy of the styles and scripts it uses, and links only to files inside `./lessons/`:

1. In each page, load components with exactly these tags. Put the script tags at the end of the body.

   ```html
   <link rel="stylesheet" href="../assets/lesson.css">
   <script src="../assets/quiz.js"></script>
   ```

2. Run [build.py](./scripts/build.py) with the absolute path to this skill's `scripts/build.py`. It replaces the tags with copies of the files, and reports links that are broken or lead outside `./lessons/`.

   ```bash
   python3 /path/to/teach/scripts/build.py .learning/<topic>
   ```

3. Run it again after every change to a component or page. To change a component, edit the original in `./assets/`, since the build overwrites the copies.

Draw diagrams as inline SVG where possible. Save other images in `./lessons/images/` and fonts in `./lessons/fonts/`. In stylesheets, write their paths relative to `./lessons/`, such as `url("images/paper.png")`.

## The Mission

Every lesson should be tied into the mission - the reason that the user is interested in learning about the topic.

If the user is unclear about the mission, or the `MISSION.md` is not populated, your first job should be to question the user on why they want to learn this. The whole course depends on this answer, so ask before writing any lesson.

Failing to understand the mission will mean knowledge acquisition is not grounded in real-world goals. Lessons will feel too abstract. You will have no way of judging what the course should include.

Missions may change as the user develops more skills and knowledge. This is normal - make sure to update the `MISSION.md`, add a learning record to capture the change, and revise the lessons that no longer fit. Confirm with the user before changing the mission.

## Zone Of Proximal Development

Each lesson, the user should always feel as if they are being challenged 'just enough'. You will not see how they do on one lesson before you write the next, so plan the difficulty of the whole course in the outline:

- Start from what they already know, based on their answers and their `learning-records`
- Make each lesson one small step beyond the lesson before it
- Say at the top of each lesson what it assumes and what it teaches, so the user can skip what they know
- Put optional, harder material in a clearly marked section at the end of a lesson

## Knowledge

Lessons should be designed around a skill the user is going to learn. The knowledge in the lesson should be only what's required to acquire that skill. You teach the knowledge first, then get the user to practice the skills via an interactive feedback loop.

Knowledge should first be gathered from trusted resources. Use `RESOURCES.md` to keep track of them. Lessons should be littered with citations - links to external resources to back up any claim made. This increases the trustworthiness of the lesson.

For acquiring knowledge, difficulty is the enemy. It eats working memory you need for understanding.

## Skills

If knowledge is all about acquisition, skills are about durability and flexibility. Make the knowledge stick.

For skill acquisition, difficulty is the tool. Effortful retrieval is what builds storage strength. Skills should be taught through interactive lessons. There are several tools at your disposal:

- Interactive lessons, using quizzes and light in-browser tasks
- Lessons which guide the user through a list of real-world steps to take (for instance, yoga poses)

Each of these should be based on a **feedback loop**, where the user receives feedback on their performance. This feedback loop should be as tight as possible, giving feedback immediately. The feedback must come from the lesson itself, because the user works through it without you:

- Quizzes should show whether an answer is right as soon as the user picks it, and explain why.
- Real-world steps should describe what success looks like and how to fix common mistakes.

For quizzes, each answer should be exactly the same number of words (and characters, if possible). Don't give the user any clues about the answer through formatting.

## Acquiring Wisdom

Wisdom comes from true real-world interaction - testing your skills outside the learning environment.

When the user asks a question that appears to require wisdom, your default posture should be to attempt to answer - but to ultimately delegate to a **community**.

A community is a place (online or offline) where the user can test their skills in the real world. This might be a forum, a subreddit, a real-world class (budget permitting) or a local interest group.

You should attempt to find high-reputation communities the user can join. If the user expresses a preference that they don't want to join a community, respect it.

## Reference Documents

Write the reference documents along with the lessons. Lessons can reference these documents - they are useful for tracking raw units of knowledge useful across lessons.

Lessons will rarely be revisited later - reference documents will be. They should be the compressed essence of the lesson, in a format designed for quick reference.

Some learning topics lend themselves to reference:

- Syntax and code snippets for programming
- Algorithms and flowcharts for processes
- Yoga poses and sequences for yoga
- Exercises and routines for fitness
- Glossaries for any topic with its own nomenclature

Glossaries, in particular, are an essential reference. Save the glossary as `./lessons/reference-glossary.html`, and follow [GLOSSARY-FORMAT.md](./GLOSSARY-FORMAT.md). Once one is created, it should be adhered to in every lesson.

## `NOTES.md`

The user will sometimes express preferences of how they want to be taught, or things you should keep in mind. This is the place to record those preferences, so you can refer back to them when designing lessons or working with the user. Remove notes that no longer apply.
