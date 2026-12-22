# Design system

For the control plane (`ngont/control/web/`) and the chat widget. Read it before you change or add a screen.

## How to design a page

1. **Name the one question the user brings.** Write it down before any markup. If a page has two, it is two pages.
2. **The headline answers it.** Not the page name: "2 changes need your decision", "The log is intact".
3. **The next action is in reach.** One black button at most. A risky or rare action is an outline, never the loudest thing.
4. **Say what it means for a claim**, then show the technical part folded away. "Not needed", not `requires_auth: false`.
5. **Remove what the user would not miss.** Then check phone width, keyboard, empty, error and long text.

| Page | The user's question | What leads |
|---|---|---|
| Overview | Does anything need me? | The number of changes that wait for this person, each with Review |
| Reviews, one change | What would be different, and does the source say so? | Old value → new value beside the marked source sentence. Unchanged rules are folded |
| Rules | What is the rule? | A large search box, already focused, that answers while you type |
| Documents | Which version is in force? | One entry per document. Older versions are folded, with Bring back |
| Policy and code | Where do they differ? | The number of differences, those rows first |
| Sources | How do I add one? | A drop area. The file name fills in ID and version |
| Governance | Who can approve, and what does it cost? | The approval rule as a sentence, then spend |
| Audit | Can I trust the log? | The result of a check that ran on opening, then who did what in words |
| Chat | What applies here? | The answer, then the approved rule behind it, open |

## The signature

**The highlighter.** Yellow under words means "this is the part that matters", as on a printed policy. It marks the source sentence, a new value,
the key words of a headline and the current page. It never decorates. **The source sits beside the rule**, because the job is to compare.

**The endpaper.** The shell is marbled paper, as inside the cover of a bound ledger, and the page is a white sheet on it (`marble.js`). The ink moves slowly
and carries one signal: cobalt when nothing waits, warming to oxblood when decisions wait for this person. The number beside Reviews says the same
in words, so color is never the only sign. Motion belongs to the endpaper alone. The sheet stays still, because people read there.
Rules for it: text only on the calm part; every ink there keeps at least 4.5 to 1 against white; gold only outside the text; a person can hold the ink still, and
it does not move when the system asks for less motion or the tab is hidden. Without WebGL the shell is plain cobalt.

## Parts (`base.css`)

- **Type**: Newsreader for headlines, rules and quoted meaning. Public Sans for everything else. Both are served by the app, so no third party sees users.
  Sizes: 38 headline, 23 section, 21 rule, 15 body, 13 smallest. No italics or capital-letter labels.
- **Color**: the shell mixes cobalt, navy, teal and oxblood. Inside the white sheet: ink for text and the main button, yellow marks,
  oxblood means danger or loss, green means live, cobalt is for links and focus. Red and green always come with a word.
- **Shape**: crisp, 4 px corners at most. Hairlines and space separate things. Boxes only for something you handle: the source, a dialog, the drop area, the decision bar. No box in a box.
- **Motion**: 180 ms on hover, one 320 ms entry when the page changes. None when the system asks for less motion.
- **Words**: plain and short. Buttons say what happens. Errors say what to do next.

## Not here

Number-tile dashboards, stock gradients, blurred color clouds, glow, icon tiles, colored side bars, cards for everything, Inter, beige pages, badges that repeat the text.

## Check

`npx impeccable detect http://localhost:8080/demo` must stay clean. It sees only signed-out pages, so also look at every signed-in page
at 1280 and 390 pixels wide.
