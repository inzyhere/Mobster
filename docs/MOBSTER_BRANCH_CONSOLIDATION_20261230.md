# Branch consolidation and recovery gate

Snapshot: 30 December 2026 UTC. This is a read-only audit, not a branch
deletion or rename. The canonical branch remains
`feature/mobster-discovery-feed`, protected and the repository's default.

## Evidence

- At canonical commit `c397acd65c0fa9c7def2be3fb4465c453a4b8984`, all five
  pages of the branch listing returned 416 distinct refs. In the first
  4,000 reachable commit records for that pinned head, 187 branch-tip SHAs
  (including the canonical branch) were present. 229 were not found in this
  bounded walk; that does not establish that they contain unmerged code.
- After #407, canonical commit
  `b6d4957d75036e1cada61e7f9347b006134ccb8a` is the reference for the
  following explicit comparisons. The old `main` head
  `84f5376349e13fd4c1da04a8dc84ae62fe004ec4` is an ancestor (0 commits
  ahead, 1,722 behind). The historic integration branch
  `integration/mobster-nov27` at
  `27b80ca7142ee19d0abb15c37529e0106678dba2` is diverged (46 ahead,
  3,127 behind). Do not remove its recovery reference on assumption of
  an identical tree or successful past squash.
- All three Mobster Render services (platform API, directory, live media)
  use the canonical ref. The directory service has auto-deploy enabled;
  API/live media do not. Two separate UniversalDownloadManager services use
  that other repository's main; they are out of scope.
- The canonical Functions workflow still references `main` and
  `integration/mobster-nov27`; Stage 1 isolated verification references
  `fix/web-video-discovery-coverage`. The release and main CI workflows
  explicitly require the canonical ref. Firebase deployment accepts an
  explicit source ref. Preserve such dependencies until converted and tested.
- Nine tag refs and six release records were observed; retain all tags and
  release assets, even if their source branch is retired. An open-PR snapshot
  was empty after #406 merge and before #407 creation. Workflow list counts
  were inconsistent, so do not infer that no job depends on a branch.
- The exact snapshot has been retained separately for reconciliation. Never
  rely on the aggregate count to identify an individual ref for removal.

## Procedure toward one permanent branch

1. Keep current default and protection while migrations and source checks
   are underway. Do not rename to literal main as a cosmetic change:
   release workflows, Render, ingress, docs and branch protections need a
   coordinated cutover. The objective is one permanent integration source,
   not the spelling of its name.
2. Refresh every head and the complete set of open pull requests, workflow
   runs and pending jobs, active deployments, remote previews, release
   targets and exact source refs. Remove or update retired workflow
   dependencies only after they are no longer required, with their
   dedicated verification passing.
3. Prove each removal tip is reachable from the canonical verified history.
   Diverged or inconclusive refs need a verified archive retaining full
   commits, tree and recovery mapping, plus an audit of their distinct
   changes before removal. A list of SHAs alone is not a backup. Squash
   merging equivalent code is not proof that unique commit objects remain
   reachable.
4. Use a supported exact-ref deletion with an expected-head guard; re-read
   the ref immediately before destructive change. Preserve default,
   protected branches, in-flight PRs and active dependency refs. Never bulk
   force-push, delete tags, replace protected history, or use an unverified
   branch cleanup script.
5. Retire proven merged/inactive short-lived branches in small batches.
   Verify canonical head, release assets, CI and deployment bindings after
   each batch. Stop if the head moved, a dependency is unclear or no exact
   guarded mutation is available.

No refs were deleted. In particular, the default canonical ref and the
old main/integration/Stage-1 dependency refs are retained. The branch audit
is separate from the production database and APK rollout.
