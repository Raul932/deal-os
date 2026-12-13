# Creator pictures: design (issue #207)

Part of the v0 "Studio console" redesign (spec of PR A: `2026-12-13-205-studio-console-design.md`). Look and layout from v0, real data and behaviour from the app, nothing faked.

## Design

**The look (copied from v0):** deep graphite-blue, one cobalt accent, Space Grotesk, every
number in JetBrains Mono, green/amber/red only for brand safety, a faint grid behind the Deal
Room, cards that rise in, a light sweeping across the running step, a pulsing dot on live
things. Sidebar: brand tile, organization switcher, "Workspaces" label, cobalt mark on the
current workspace, Live URL Analyzer card at the bottom. No top bar. Each page opens with a
small cobalt label, a headline and one sentence.

**Rules**
- Copy v0's markup and classes file by file onto the app's real components. Behaviour, data
  calls, labels that state facts, and accessibility attributes stay the app's.
- Leave out what the app does not have: the signed-in user block, the "Use the Pepsi sample"
  button, timers that fake a run, v0's toasts, the `/welcome` page.
- v0 headlines are used as written. Ledes stay the app's own where v0's would claim something
  the app does not do.
- The client share page, contract and printed sheets stay light (v0's "paper" values).
- Pictures are the creator's own profile picture, stored as a file so they work offline. A
  creator with no reachable picture shows initials on a tinted tile, never a stand-in face.

**Non-goals:** new features, new screens, response-model changes, sonner toasts.

**Approach chosen:** a foundation PR that changes every screen at once, then one PR per
screen. Rejected: one big PR (unreviewable, collides with every open PR), and a palette-only
swap (leaves the old layout, so it would not look like v0).

**My calls** (say so if any is wrong)
1. `tabular-nums` also switches to the mono face, so all existing numbers change in one rule.
2. Motion respects "reduce motion" (v0 does not).
3. The existing `severity-hard/soft/clean` names stay; v0's `block/warn/clean` become aliases.
4. Up to 4 Instagram-only creators may end with initials; the script takes a picture file
   for them by hand.
5. I checked the design myself instead of sending it to a reviewer agent.

