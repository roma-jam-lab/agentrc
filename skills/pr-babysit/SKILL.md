---
name: pr-babysit
description: Fact-collector scripts of the pr-babysit workflow, its publishing push, and the reader of a finished launch. Use when a pr-babysit prompt names one, to reproduce by hand what the workflow saw, or to read a launch's result.
---

# pr-babysit's scripts

Each script prints one JSON line, the last on stdout, and the workflow decides
on it. Under `AGENTRC_EMIT=<file>`, as the workflow's relay runs it, the script
also writes that line to the new `<file>` as a data module the workflow loads
with `workflow({scriptPath})`, so no model copies it (`lib/seal.py`'s `emit`);
the file is claimed before the script does anything, and a claim that fails
exits at once, nothing done, with the status `lib/seal.py`'s `claim` gives.
`facts.py emit-dir` makes a launch's directory for those files under the git
common dir, with an `emit-dir.js` data module, written as an emitted line is,
naming it and the nonce the run prints; that path and nonce are the values a
model copies, which the workflow loads that module to check, and the files'
self-naming and seals give consistency, not freshness. An `{"error": ...}` line
with exit 2 means the facts could not be collected or contradict each other:
the workflow refuses to publish, and the caller never fills in what is
missing. Each script's docstring says what it reports.

A script that calls gh names the PR's repository with `--repo OWNER/NAME`, or
else the one the checkout's remotes name alone, and refuses a checkout whose
remotes name several with none marked `gh-resolved` (`facts.py`'s `bind_repo`).

```bash
S="${AGENTRC_DIR:-$HOME/.claude}/skills/pr-babysit/scripts"
python3 "$S/preflight.py" --pr N [--repo R] [--needs P] [--module M]  # the checkout, the PR it must stay and this interpreter; P a script the workflow calls, M a module it needs
python3 "$S/preflight.py" --recheck            # before a commit: has the checkout moved?
python3 "$S/preflight.py" --state N [--repo R]  # before a GitHub write: is the PR still OPEN?
python3 "$S/harvest.py" --pr N [--repo R] --reviewers coderabbit,greptile --auto-run coderabbit  # bot states + review comments + people's comments awaiting an answer
python3 "$S/hooks.py" [--deadline-seconds N] 'src/a.c' 'docs/b.rst'   # from the checkout's top level; killed past N s (540), cleanup 20 s more
python3 "$S/commits.py" commit [--skip-hooks <ids>] [--receipt <file> --request <r>] 'src/a.c' < msg  # commit exactly these paths, the message on stdin; the line saved to a new <file>; <ids> added to pre-commit's SKIP
python3 "$S/commits.py" receipt <file> --request <r> --parent <sha> 'src/a.c'  # what that commit printed, for this request, parent and paths only
python3 "$S/commits.py" head --parent <sha> 'src/a.c'  # audit the commit at HEAD, made on <sha> from these paths
python3 "$S/commits.py" chain <from> <to> --published <pr-head> --base <base-head> --tip <base-tip>  # audit from..to for adoption, full SHAs; preflight's prBase and prBaseTip
python3 "$S/push.py" --remote origin --branch <b> --sha <sha> --push-url <url> [--open-pr N] [--pr N] [--repo R]
python3 "$S/sonar.py" --pr N [--repo R] --head <sha> --manifest <file> [--receipt <path>]  # mark answered code-scanning comments' SonarCloud issues false positive; a saved --receipt replays
python3 "$S/coderabbit_trigger.py" --pr N [--repo R] --head <sha> [--request]  # tick CodeRabbit's Trigger review box when it skipped the head for a manual review; --request comments `@coderabbitai review` once its rate limit has reset, on such a skip no tick asked for, or when its review of the head failed, and `@coderabbitai full review` when it skipped the head with no files to review
python3 "$S/greptile_trigger.py" --pr N [--repo R] --head <sha>  # comment `@greptileai` once per head, recorded under the git common dir
python3 "$S/ci_recover.py" --pr N [--repo R] --head <sha> --wait-minutes M  # cancel and re-run, once per run attempt, an Actions run on the head queued with no job past M minutes; recorded under the git common dir
python3 "$S/build.py" --path 'src/a.c' --command 'make -C <BUILD>' [--base-sha SHA] [--setup L] [--require T] [--job DIR --wait-seconds S --timeout-seconds T]  # build the checkout as it stands; --job detached, waited on S seconds a call
python3 "$S/scope_check.py" --path 'src/a.c' --path 'test/test_a.c'  # which paths a fix writer may edit or create
python3 "$S/state_transfer.py" <saved output>  # a stateRef's state whole with its digest; under AGENTRC_EMIT one past 384 KiB in parts beside that file
python3 "$S/facts.py" emit-dir                 # a new directory for one launch's AGENTRC_EMIT files, and its nonce; ones unwritten for 14 days go
python3 "$S/launch_result.py" --output <saved output> [--state-ref F:D] [--checkout DIR] [--keys]  # the caller's reading of a launch; --keys: settled failures' keys too
python3 "$S/merge.py" --pr-url <url> --base <branch> --checkout DIR --output <saved output> --state-digest D [--waive BOT] [--merge]  # chief's merge gate; inspects without --merge; --waive drops a bot from the required reviews, and a last launch's stop on that bot alone, on the owner's word, recorded as `waived`
```

`merge.py --merge` is chief-only, under `agents/chief.md`'s merge exception, and `--waive` only on the owner's word that
the merge goes without that bot; a bot left out of `autoRun` alone is never waived, and waiving both is refused. A red
CI goes with the merge only when the launch's `acceptedFailures` explain every failed check, as the very executions it
judged, and none is a required check; the receipt's `accepted` records them.

Launch the workflow from the root its scripts run from (Workflow
`scriptPath: "${AGENTRC_DIR:-$HOME/.claude}/workflows/pr-babysit.js"`, expanded
in the shell first), not by its name: a named launch loads the user scope's
saved `workflows/pr-babysit.js`, which `AGENTRC_DIR` does not change, and a
session started before an agentrc update may hold an older copy of the script
while the skills' scripts are already new. A copy whose collector prints
another output contract stops `collector-skew` (collect.py's `contract`; a
line with none is a failed collection, not skew), one calling a script the
install lacks `stale-workflow`, and one whose `facts.py` lacks `emit-dir`
stops `preflight-failed` naming both checkouts and their HEADs.

`launch_result.py` is the caller's, not the workflow's: it condenses a finished
launch, lists the `blockers` to settle before continuing, and shows as `pinned`
the arguments the state is fixed to, which a continuation passes unchanged.
A head whose only CI left is Actions runs awaiting a maintainer's approval (collect.py's `awaiting-approval`) stops
`ci-awaiting-approval` at the CI lane's read, naming them in `awaitingApproval`; nothing here approves or re-runs them.
A comment by a trusted person (author_association OWNER, MEMBER or COLLABORATOR, not a Bot account, not the PR's author)
that still waits for an answer, harvest.py's `humanWaiting`, stops `human-review-pending` before any trigger, fix, reply
or push, an adoption's included, naming each in `humanWaiting`; it is the human's to settle, never a bot finding, and
`merge.py` refuses while one waits. Comments by the account the run acts as are its own, so they neither wait nor, unless
it is the PR's author, answer a top-level comment; even then a request to a bot, an empty review body (a thread reply)
or a pr-reply reply quoting another comment answers none, and an issue comment edited after its answer waits again. A
person's inline comment is settled only by the PR author's later reply, when the author is not the run's account, or by
a resolve by hand: a bot's reply or the run's own answers nothing, since GitHub cannot tell a reply that raced the
comment from one that answered it. On a PR the run's account authored, every such comment waits until its thread is
resolved. `reply.py` neither replies in nor resolves a thread where one waits.
A launch on a PR no longer open stops `pr-merged` or `pr-closed`, at preflight or at the CI lane's next read; nothing is left to continue. Every GitHub or SonarCloud write reads the state first (`preflight.py --state`, or `push.py --open-pr` for a push) and goes on only for an OPEN PR; an unreadable state stops `pr-state-unread`.
`preflight.py`, `harvest.py`, `scope_check.py`, `state_transfer.py`, `launch_result.py` and `commits.py` only read, except that
each writes its AGENTRC_EMIT file, `preflight.py` creates the launch's receipts directory and `commits.py commit` stages and commits exactly its paths, saving its receipt; `hooks.py` runs the repository's hooks, which may rewrite
files, and reruns failed ones alone in a temporary worktree of HEAD it then removes with its registration; its
docstring says which failures that excuses from the verdict and the commit's SKIP; `build.py`
builds the checkout in a fresh build directory; `push.py` publishes `<sha>` and reads back
where it landed, `sonar.py` comments on and resolves SonarCloud issues, and `coderabbit_trigger.py` edits
CodeRabbit's summary comment to tick its Trigger review box, or with `--request` posts one `@coderabbitai review` (or `full review`) comment, and `greptile_trigger.py` posts one `@greptileai` comment, and `merge.py --merge` merges the PR. Run any of them by hand only with the user's authorization to publish there.

## Arguments

`ARGUMENTS.md` beside this file lists the workflow's arguments: read it
before launching the workflow or reading its argument errors.

## One read-only cycle in Codex CLI

From an existing clean checkout of the PR head, use its project's reviewer
list and the subset that auto-runs. Pass an empty reviewer list when the
project uses no review bots. Use a trusted installation of this skill.
GitHub provides the PR diff, so the recorded base and live base tip need
not exist in the local checkout. The evaluator never fetches commits or
modifies the target repository.

```bash
python3 <skill-directory>/scripts/evaluate.py --repo OWNER/NAME --pr N \
  --reviewers BOT1,BOT2 --auto-run BOT1
```

Repeat `--ignore-check NAME` for check names the project tracks separately
from CI. Requires GitHub CLI (`gh`) 2.97.0 or later for diff collection.
The collectors use the caller's `gh` authentication for reads.
The judge reuses the saved Codex CLI sign-in from `CODEX_HOME` (default
`~/.codex`) with access to the desktop keyring. Run `codex login` to sign in
with ChatGPT. The session ignores user configuration and runs from private scratch with a fresh home,
read-only sandboxing, approvals disabled, and no shell, web search, hooks,
or configured connectors. Only the CLI's model inference transport needs
network access. CI judgment uses collected diagnostics and comparisons.

The command prints one JSON report with the PR head, GitHub's recorded base,
the live base tip, and `diffEvidence` with the GitHub PR diff's source,
SHA-256 digest and changed-file, addition and deletion counts. GitHub's raw
PR diff is retrieved using its pull request REST endpoint and validated
against the PR's change counts. An unavailable, malformed or incomplete
diff, binary changes without textual evidence, or non-UTF-8 diff text
stops evaluation with an explicit error. An empty diff is accepted only
when GitHub reports zero changed files, additions and deletions. The diff
and complete judge input are each limited to 256 KiB; oversized evidence
fails without truncation. A changed pin, review snapshot, CI inventory or
diff discards the judgment and returns `stale`, even when the head commit
is unchanged. A trusted human's waiting comment
returns `human-review-pending` before model judgment. Exit 2 means the
evaluation failed or became stale. The report is for human review.

## Repair planning

Use `evaluate.py` as the evidence source for a read-only planning step. The
planner proposes actions for the evaluated snapshot and records the reason for
each action. Evaluation remains a judgment of the evidence. A valid finding
still needs a justified correction before it qualifies for repair.

| Action         | When to propose it |
|----------------|---|
| `fix`          | A verified defect has a justified, in-scope correction and a concrete verification method. |
| `investigate`  | Evidence, root cause, correction or verification is insufficient. Name the missing evidence and how to obtain it. |
| `human-decision` | The correction requires an architectural or policy choice reserved for the maintainer. Explain the decision and alternatives. |
| `ignore`       | The finding is invalid, stale, already addressed or otherwise non-actionable. Record why. |
| `wait`         | Review or CI results are unavailable. Identify the pending result and when to evaluate again. |

For an `evaluated` report, consider every comment and check verdict:

- `valid` and `real` are candidates for `fix` only when the evidence establishes
  the defect and supports a correction. Choose `investigate` when the correction
  is uncertain, `human-decision` for architectural choices, or `ignore` for a
  verified but non-actionable finding, with the reason recorded.
- `unclear`, `mixed` and `unclassified` require `investigate` unless the missing
  evidence is already pending, in which case use `wait`. For `mixed`, identify
  the individual claims before proposing a correction.
- `invalid`, `stale` and `no-finding` normally lead to `ignore`.
- `infrastructure` requires a decision about CI recovery. Investigate when the
  recovery is uncertain, wait when another attempt is pending, or ignore only
  with evidence that the finding is non-actionable.

Group findings by the same verified root cause and affected behavior, including
CI failures that corroborate reviewer findings. Preserve every original comment
ID and full check ID with its verdict and evidence. Give each group one proposed
repair, rationale and verification method. Similar wording or a shared file
alone is insufficient to establish duplication. If evidence conflicts, retain
it and investigate the group before proposing a fix. For a comment covering
multiple defects, retain its ID against each applicable group and identify which
claim each group addresses.

Each proposed plan carries the report's repository, PR, head, base, base tip,
review fingerprint and diff evidence digest. Every evaluated ID is accounted
for, and pending bot and CI states produce separate wait entries as needed.
The planner consumes the evaluator's summary and verdict evidence along with
the pinned review and CI evidence when available. The report alone does not
contain the full diff, original comments or diagnostic logs. Where those are
necessary to justify an action, propose investigation and obtain them through
read-only collection for the same snapshot.

A report with `human-review-pending` produces a `human-decision` for the waiting
human comments and blocks repair planning until they are settled. A `stale` or
`evaluation-failed` report produces `wait` when fresh evidence can be collected,
or `investigate` when collection itself requires diagnosis. A `pr-ended` report
ends planning. Re-evaluate after any change to the pin, review snapshot or CI
inventory before using a plan. The plan is advisory and does not authorize edits,
replies, CI reruns, commits, pushes or merges.

### Current evaluator scenario

The fixture in `tests/test_pr_babysit_evaluate.py` reports comment `12` as
`unclear` with evidence `Diff omits x`, and the linked CI check as `real` with
`Test x failed`. Both warrant `investigate`: inspect the missing code context
for the comment, and obtain the failing test's diagnostics and causal path for
the CI check. The real failure alone does not establish a justified correction.
Group the two only if subsequent evidence demonstrates the same underlying
defect. Linkless failed or cancelled checks (`ci-inventory:N`) are likewise
`investigate` entries because their execution evidence is missing.
