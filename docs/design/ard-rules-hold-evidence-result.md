# Design note: the ARD rules hold, reported as an Evidence Result through the one gate

Status: round 1, for Codex, Kimi, the Sherlock2 twin and the real Sherlock2. Codex's plan review (round 0) is folded
in. Issue: [evidencebook-skills#943](https://github.com/action-state-group/evidencebook-skills/issues/943), step 1
(design) of the ARD end state epic [#820](https://github.com/action-state-group/evidencebook-skills/issues/820). This
note's PR has no code.

**The bar.** The register row `rules hold | Evidence Result via the one gate`, filed on Sherlock2's review of the epic
plan (buzz://message?channel=0d760ea3-529d-4dec-b309-24184967f8e0&id=1414d17193f, thread 3a9f282d, as quoted on #943).
Latest Steven ruling on this row: none yet. The nearest ruling, which this note follows, is ops `spec` u549 (2026-11-01):
a referee "recomputes the pinned Terms Pack (everyday/seller, by digest) ... and seals an Evidence Result
(met/not_met/not_evaluable per rule)". When this note is done, the path to the row is designed and split into owned
issues (section 7). The row stays Missing until those issues land.

Sources read, at these commits: evidencebook-skills 88034d6, evidencebook b610bef, capsule-cli 9acb91c,
agent-action-capsule 07efd78, capsule-engine 38b1dc8. Every file:line below is at these commits.

## 1. Two checks, kept apart

A rules hold today is one thing: the pre-action check. This row asks for a second thing, an Evidence Result. The two
answer different questions.

| | Pre-action check | Evidence Result |
|---|---|---|
| Question | May this payment go ahead now, or must the person say yes first? | For each rule of the pinned pack, was it met for this payment, and on what evidence? |
| When | Before anything is sent or paid | After the check's verdict record is sealed |
| Answer | `pass`, `pause` or `deny` on the check; `allow`, `refuse` or `ask_human` under the check-plugin contract | One claim per rule: sufficiency and verdict (`met`, `not_met`, `not_evaluable`) |
| Who acts on it | The demo, which asks the person, and capsulectl, which refuses a send without a yes | Nobody acts on it. A reader (a report, a page) shows it |
| Gate | capsulectl's deal check (`deal check`, and the recheck at send) | The Evidence Result gate (section 2) |

The pre-action check stays as it is. This note changes nothing a person sees or does before paying. Today it runs like
this:

1. The demo calls `deal check` for the payment (`demo/ard/buyer.py:386-392`, `check_payment`).
2. capsulectl runs the profile's pinned rules checker, capsule-engine `guard check` with the person's limits
   (`demo/ard/limits.py:145-162`, `pin`), from `deal check` (evidencebook `capsulectl/internal/deal/deal.go:2392`,
   `runRulesChecker`).
3. The checker prints `external-check-result/v0`. It gives one finding per rule, and one per caps period for the
   spending-limit rule (capsule-engine `go/cmd/capsule-engine/guard_check.go:350`, `externalResultOf`, and `:376`,
   `capsFindings`).
4. capsulectl seals what the rules said in the check's `verdict` record (section 3), and pauses the check when a finding
   asks.
5. The demo reads the hold from the check's output (`demo/ard/limits.py:217`, `read`) and shows the held-order dialog
   (`demo/ard/buyer.py:416-425`, `question`). The person's answer is sealed as an `approval` record (`deal approve`,
   `demo/ard/buyer.py:583, 587`).

The two checks join at one sealed record, the `verdict` record. The pre-action check writes it, and the Evidence Result
cites it. Nothing else crosses between them. The Result never changes what the check decided, and the check never waits
for the Result or its reader (section 4, failures).

## 2. The one gate

The gate is agent-action-capsule's Evidence Result validator, `go/evidenceresult`: the schema and the cross-element
rules of `spec/evidence-result-v0.md`, the same rules as the Python reference. It has two entry points over one check:
`Check` (`go/evidenceresult/result.go:218`) and `CheckRecords` (`:228`). capsule-cli adopted it and deleted its own copy
in capsule-cli#473. capsulectl verbs enter it through `cli.CheckResult` (capsule-cli `cli/result.go:76`), which calls
`CheckRecords` and adds only the `--contract` match.

| Side | File:line | What it does |
|---|---|---|
| Producer, deal plugin | evidencebook `capsulectl/internal/deal/deal_terms_seal.go:186` | `deal terms-result` checks its Result with `cli.CheckResult` |
| Producer, seal | evidencebook `result_seal.go:95` (`Book.SealResult`), called at `deal_terms_seal.go:194` | Seals the checked Result as one `evidence_result` record on the deal's results book `deal/<id>/results` (`deal_books.go:306`) |
| Producer, book plugin | evidencebook `capsulectl/internal/book/resultschema.go:103`, sealed at `resultbuild.go:713` | `book result build`: the same gate and the same seal |
| Producer, engine over a book | evidencebook `agentact/agentact.go:157-170` | `agentact.EvaluatePack` checks with `evidenceresult.Check`, then `Book.SealResultOnce` (`result_seal.go:25`) |
| Reader | evidencebook `report/report.go:428` | The report runs `cli.CheckResult` again on a bundle's root Result before it renders anything |

**What the gate does not check.** For a plain requirement claim, the gate checks the document: its shape, the
sufficiency and verdict pairing, the buckets and the coverage counts. It reads cited records only for `close` and
`calibration` claims. A well-formed claim with an invented digest, or with the wrong outcome for a rule, passes it. So
the producer admits a claim before it calls the gate (section 4), and the reader resolves every cited digest before it
counts a claim as supported (evidencebook `report/report.go:897-903`, `unsupportedClaims`, which a viewer renders as
`unsupported`, never met).

The rules hold's Result takes the deal plugin's row: the producer's admission checks, then `cli.CheckResult`, then
`Book.SealResult` on `deal/<id>/results`. It adds no new gate and no new seal path.

## 3. Which recorded fact backs which requirement

The contract text (agent-action-capsule `spec/evidence-result-v0.md`):

> A claim is one requirement of one contract version, evaluated once. (line 48, the 2026-09-22 ruling, quoted there
> verbatim)

> A claim MUST cite exactly one requirement (`requirement_ref`) of exactly one contract version (`contract_ref`, the
> compact `<contract_id>@<version>` reference ...). (line 66)

> A claim never re-derives, and never self-declares, its own sufficiency — "the evidence record never self-declares that
> it satisfies a requirement; the Evidence Contract defines sufficiency." (lines 125-126)

And the tier a claim states (agent-action-capsule `spec/evidence-plan-ir-v0.md:158`, mirrored by the Result's `tier`):

> `recomputed` | The result is mechanically reproducible: a deterministic function of the node's cited inputs, with no
> model inference or human judgment in the loop.

**The contract.** The pinned pack, as the check sealed it: the rules block's `ruleset_id` and `definition_digest`,
never a version this note assumes. The ARD pins no pack, so `guard check` runs its buyer default, `asg/everyday/0.3.10`
today (`guard_check.go:288-291`). `contract_ref` is that id written by the rule `agentact.packContractRef` already
applies (`agentact/agentact.go:191`): the last `/` becomes `@`, so `asg/everyday@0.3.10`. The pack is the Evidence
Contract here, as it is for `EvaluatePack` and for u549's referee.

**The requirement.** A rule of that pack, one `obligations[].id` of the pack source (for 0.3.10, capsule-engine
`go/packs/everyday-0.3.10/pack-source.yaml:84-319`, `r01-research-and-prepare` to `r25-no-bypassing-safeguards`). A
finding's `id` is the rule id, except for the spending-limit rule. Its findings are `r05-spending-limits#per_purchase`
and `r05-spending-limits#7d` (`guard_check.go:405-415`): two comparisons of one rule, so one requirement. The claim for
`r05-spending-limits` follows the engine's own rule-level verdict (capsule-engine `go/guard/checks.go:438-452`), in this
order:

1. Any configured period failed: `not_met`, even when the other period could not be evaluated.
2. Otherwise, any configured period not evaluable: `not_evaluable`.
3. Otherwise, every configured period passed: `met`.

A period is configured unless the pin leaves it unchecked (`--unchecked-caps`, `demo/ard/limits.py:162`). An unchecked
period has no finding (`guard_check.go:383-387`) and plays no part in the claim. A configured period with no finding is
an admission failure, so no Result is produced (section 4). The producer reads which periods are configured from the
profile's pin in the same `deal check` run, and the follow-up seals that set with the check (section 7, item 1), so a
reader can tell an unset period from a missing one.

**Coverage.** A rule the check reports `not_applicable` is no claim and counts in
`aggregate.coverage.excluded_not_applicable`, as in `EvaluatePack` (`agentact/agentact.go:284-298`). The Result also
carries `aggregate.coverage.requirements_covered` (`spec/evidence-result-v0.md:226-240`). It lists every rule that has a
claim or an exclusion, so a rule of the pack that the check did not report reads as not run, never as met. A finding
whose id is no rule of the pack (the engine's own reference rows) is neither a claim nor an exclusion, as in
`EvaluatePack` (`agentact/agentact.go:252-256, 274-277`).

**The recorded fact.** The rules block of the check's sealed `verdict` record, written by evidencebook
`capsulectl/internal/deal/deal_profile.go:1162` (`rulesBody`, `:420-470`). On x-deal-v1, which the ARD uses,
`v1Record` takes the journal record's body from the same builder (`deal_v1_events.go:242-286`). The block holds, as
data and with no checker wording in the clear:

| Rules block member | Backs |
|---|---|
| `ruleset_id`, `definition_digest` | `contract_ref`, and the check that the pack whose rules the producer names is the pack that ran |
| `checker_sha256` | which executable evaluated; bound through the cited record, not a claim member |
| `findings[].id` | `requirement_ref`, with its `#period` part dropped |
| `findings[].verdict` | the claim's sufficiency and verdict, by the mapping below |
| `findings[].limit`, `findings[].value` | nothing on the claim. They stay in the cited record, where a reader finds the figures |
| `findings[].disposition` (`ask`, `deny`) | nothing. It is what the rule's result did to the action, which is the pre-action check's business |
| `tier` | the claim's `tier`: `recomputed` only when the block says `recomputed` and the inputs are bound (below); otherwise no Result |

The mapping is the one `EvaluatePack` uses (`agentact/agentact.go:284-298`): `pass` is `SATISFIED`/`met`, `fail` is
`SATISFIED`/`not_met`, and `not_evaluable` is `INSUFFICIENT`/`not_evaluable`.

**Evidence: the inputs, bound by digest.** A `recomputed` claim is a deterministic function of its cited inputs, so it
must cite them. A claim that only read back the checker's sealed outcome would rest on the checker's word, not on the
inputs. Each claim's `evidence[]` is:

- the `snapshot` record the check judged (the verdict record's `checks` reference, `deal_profile.go:1147`);
- the `verdict` record, which binds the exact pack (`definition_digest`), the exact executable (`checker_sha256`), and
  the exact input the checker read.

Today the verdict record does not bind that input in every case. It binds the checker's input only when the
counterparty's History was given (`received_history.input_sha256`, `rules_received_history.go:229-276`). It does not
bind the files the pin passes the checker, such as the person's limits profile. The follow-up adds that binding to every
evaluated rules block, in the same form: the SHA-256 of the JCS of the `external-check-input/v0` document the checker
read, the SHA-256 of each file the pin's command names, and the periods the pin leaves unchecked (section 7, item 1).
With them, an owner holding the inputs can rerun the pinned pack and get the same findings. A check without that binding
gets no Result.

The digests the claim cites are the journal records' own digests. They are never the local event id x-deal-v1 uses to
chain a verdict to its check (`v1EventID`, `deal_v1_events.go:123-128`), which is a hash of the deal id and a sequence
number, not of a record. `grade` is `self-attested`, as for every Result the deal and agentact producers seal today.

**What is not a claim.**

- The held-order dialog (`screens.hold_question`, `demo/ard/screens.py:564-588`) and the card: text a person was shown.
  The record holds only a commitment to the card (`card_commitment`).
- The person's answer: the `approval` record (`deal_profile.go:1214-1232`: `choice`, `proceed`, `approver`, and a
  commitment to what was said). No rule of the pack is "the person said yes", so the answer answers no requirement. A
  reader that shows the hold shows the answer beside the claims, from the approval record.
- The check's own `verdict` (`pause`) and the check-plugin answer (`allow`, `refuse`, `ask_human`, capsule-emit#536):
  the pre-action decision. The check-plugin answer carries only reason codes such as `rules_escalate` (evidencebook
  `capsulectl/internal/deal/check_plugin.go:300-309`), never finding ids, so it cannot back a requirement claim.

## 4. Who produces the claim, and when it is refused

**Producer.** evidencebook's deal plugin, inside `deal check` and the x-deal-v1 check (`deal_v1_check.go`), right after
the `verdict` record with an evaluated rules block is committed. That is before the person is asked anything. Every
evaluated rules block gets one Result, held or not. A Result for holds alone would add a branch and report the same
claims, and it would tie the row to the open question of which pauses count as holds
([#904](https://github.com/action-state-group/evidencebook-skills/issues/904)).

**Where the code goes.** The projection from a sealed rules block to claims goes in evidencebook `agentact`, beside
`evaluateActs`. It shares one function with `evaluateActs` for the verdict mapping and reuses `packContractRef`, so
there is one mapping from a rule's verdict to a claim. It also keeps one place where the engine's packs meet a book (the
`agentact` package comment, evidencebook#1282). It does not call `EvaluatePack`, which reruns the engine over a book's
`agent_act` records and seals its own Result. Reading the verdict record from the deal's journal, admitting it, and
sealing on the results book stay in the deal plugin. The capsulectl module already requires evidencebook
(`capsulectl/go.mod:11`), so the deal plugin can import `agentact`.

Two capsule-engine precedents exist and are not reused, because neither takes a deal's pre-action verdict as input:

- `claim_from_guard_constraint` (`python/capsule_engine/report/result_from_folds.py:237-271`) projects the constraint
  records of a sealed guard decision capsule.
- The referee of u549 recomputes a pack over both parties' records for a dispute.

**Admission (before the gate).** The producer:

1. Reads the verdict record from the deal's journal by its record digest, and the snapshot record it cites.
2. Loads the pack by `ruleset_id` from capsule-engine's embedded list (`go/pack/registry_gen.go:94`, `pack.Embedded`,
   the list `guard check` itself picks from at `guard_check.go:330-336`) and requires its `DefinitionDigest` to equal
   the block's `definition_digest`.
3. Maps each finding to a rule of that pack, folding the caps periods as in section 3.

Then it builds the Result. Its `generated_at` is the verdict record's committed time, so a retry builds the same document
(as `EvaluatePack` uses its last act's time, `agentact/agentact.go:306-311`). It calls `cli.CheckResult` on it and seals
it with `Book.SealResultOnce` on `deal/<id>/results`, linked to the verdict record.

**When nothing is produced.**

- The rules block is not `evaluated` (no checker configured, or the checker did not answer). No requirement was
  evaluated, and the block already records the cause. This is not an error.
- The block lacks the input binding, or its `tier` is not `recomputed`. This is a refusal.
- The pack cannot be loaded, its digest differs, a finding's verdict maps to no Result verdict, or a configured caps
  period has no finding. This is a refusal.
- `cli.CheckResult` refuses the document. This is a producer bug and a refusal.

**Failures never change the payment.** The check's verdict is already sealed when the Result is built. A refusal or a
failed seal does not change the check's verdict, its exit status or what the demo shows. That keeps this row's change
out of the payment path, so it needs no ruling on payment behavior. The check's output says what happened: the sealed
Result's record id, or that none was sealed and why. A seal that committed the record and then failed on its checkpoint
reports the record id with the error (`result_seal.go:81-120`). The seal is retried by the verdict record's digest, from
the next deal verb on that deal (`deal approve`, `deal settle`, `deal report`). `Book.SealResultOnce` holds the book's
report lock and reuses a record with the same statement and links (`result_seal.go:12-25`), so a retry seals once and
never reruns a payment step.

**Keeping the terms Result apart.** `deal/<id>/results` already holds `deal terms-result`'s Results. Its look-up takes
the newest `evidence_result` record (`deal_terms_seal.go:113-134`), and its share defaults to the newest
(`deal_terms_seal.go:390-398`). The follow-up scopes both to the terms contract (`evidencebook.DealReconcileContractRef`)
before the rules Result can land in the same book. A rules Result is never shared by `deal terms-result`, and the
results book is never part of a copy of the deal (`deal_terms_seal.go:26-27`). So the counterparty never receives the
buyer's rule results or limits. Showing them to anyone else would be a new disclosure and needs its own ruling.

## 5. Existing issues this note relies on

- [#941](https://github.com/action-state-group/evidencebook-skills/issues/941) moves the rules check to `capsulectl
  actionstate check`. Whatever verb runs the check, the join needs the checker's findings sealed per rule (id, verdict,
  ruleset id, definition digest, tier) with the input binding, in a record the Result can cite by its digest. A path
  that seals only an `allow`, `refuse` or `ask_human` answer is enough for the pre-action check and not enough for this
  row. This is posted on #941 as an acceptance line, not filed as a new issue.
- [#266](https://github.com/action-state-group/evidencebook-skills/issues/266) seals a declined hold or a deny in the
  deal and shows it on the receipt with nothing paid. Its verdict and approval records are the ones this Result cites
  and shows beside. It needs no change.
- [#904](https://github.com/action-state-group/evidencebook-skills/issues/904) decides whether a pause caused only by a
  rule that could not be checked is shown as a hold. The Result does not depend on it: it reports every evaluated check.
- [capsule-emit#536](https://github.com/action-state-group/capsule-emit/issues/536) (closed) is the check-plugin
  contract and its recorded answer: the pre-action side only.
- [capsule-cli#473](https://github.com/action-state-group/capsule-cli/issues/473) (closed) is the gate's adoption.

## 6. What already exists, and is reused

| Need | Exists | Source |
|---|---|---|
| The gate | `evidenceresult.Check` and `CheckRecords`, entered by `cli.CheckResult` | agent-action-capsule `go/evidenceresult/result.go:218,228`; capsule-cli `cli/result.go:76` |
| The seal and its results book | `Book.SealResultOnce`, `deal/<id>/results` | evidencebook `result_seal.go:25`; `deal_books.go:306` |
| Rule verdict to claim | `agentact.evaluateActs`'s mapping | evidencebook `agentact/agentact.go:284-298` |
| Pack id to `contract_ref` | `agentact.packContractRef` | evidencebook `agentact/agentact.go:191` |
| The pack by id and digest | `pack.Embedded` | capsule-engine `go/pack/registry_gen.go:94` |
| The recorded fact | the verdict record's rules block | evidencebook `deal_profile.go:420-470, 1162` |
| An input digest in the same form | `received_history.input_sha256` | evidencebook `rules_received_history.go:229-276` |
| A reader that checks before it renders | `report` and its `unsupported` count | evidencebook `report/report.go:428, 897-903` |

## 7. Follow-up issues

Both are filed in evidencebook, each a sub-issue of #820 and linked from #943. Each carries its Files, its acceptance,
and the real hold it is accepted on: the ARD buyer with a per-order limit below the chosen seller's price, so the x-deal-v1
`deal check` pauses on `r05-spending-limits#per_purchase`.

1. **evidencebook: `deal check` seals the rules check's Evidence Result.** The input binding on every evaluated rules
   block, the projection in `agentact`, admission, the seal and its retry, and the terms scoping (sections 3 and 4).
   (link once filed)
2. **evidencebook: the owner's report resolves a rules claim's evidence in the deal's journal.** A rules Result's
   evidence is in the deal's journal, not in the results book. `unsupportedClaims` resolves only within one bundle, so
   today the claim would render `unsupported`. The owner-side reader verifies the deal's own bundle beside the results
   book's bundle and resolves the cited verdict and snapshot records there. A digest it cannot resolve stays
   `unsupported`. (link once filed)

## 8. Questions for Sherlock2

1. **Door confirmation.** The follow-up adds an input binding to the verdict record's rules block (input digest, pinned
   file digests, unchecked periods), and seals one `evidence_result` record per evaluated check on the buyer's own
   results book. It adds no record type and no disclosure. Does it carry no product meaning, and does it stay inside the
   neutrality boundary?
2. **What.** No page shows the hold's Result in this row. The demo's receipt page shows no approval (Sherlock2's ruling
   on evidencebook-skills#927, option A), and a page that shows the hold is a later what question. Agreed?
