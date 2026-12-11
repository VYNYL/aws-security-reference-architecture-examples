# VYNYL SRA Deployment Runbook (`vynyl-sra-base`)

This branch is VYNYL's maintained base for deploying the AWS Security Reference Architecture
(SRA) to **non–Control Tower** AWS Organizations. It is the upstream `aws-samples`
SRA at commit **`0b246fc`** (main, 2026-12-10) plus a small set of generic bug fixes (below) that are required
for the SRA to deploy successfully against the **current AWS APIs**.

> **Deploy any new org's `easy_setup` CodeBuild project from this branch.** All
> org-specific values (account IDs, regions, emails, which solutions to enable) go in the
> **CloudFormation stack parameters**, never in this branch.

First proven on the OCR org (June 2026). OCR runs this branch (`vynyl-sra-base`) directly.

---

## What's patched vs. upstream `0b246fc`

| # | File | Change | Why |
|---|---|---|---|
| ~~1~~ | `solutions/cloudtrail/cloudtrail_org/lambda/src/app.py` | **Dropped 2026-12-11.** It changed the data-event ARNs `arn:aws:s3:::*`→`arn:aws:s3:::` and `:lambda:*`→`:lambda`. | Fixed upstream in `98971a4`, which uses the same values. The current CloudTrail API rejects the old wildcard forms (`InvalidEventSelectorsException`). |
| 2 | `solutions/guardduty/guardduty_org/lambda/src/guardduty.py` `verify_and_update_members`; tests in `tests/guardduty_org/test_vynyl_nonfatal_check_members.py` | An account that is not yet a member is **non-fatal**: log a warning, update only the confirmed members, and skip the update when none are confirmed. A Region with no detector still raises. | Upstream now has the per-Region client (`501e3fc`) and a 300 s per-Region wait (`7ce426a`), which replaced the rest of the old patch. It still raises "Check members failure", which rolls back first-time org enablement. Org auto-enable enrolls the stragglers in the background, so going ahead with a warning is safe. |
| 3 | `easy_setup/templates/sra-easy-setup.yaml` | CodeBuild image `aws/codebuild/standard:5.0`→`7.0` | `standard:5.0`'s Python 3.9 is **EOL** and can't `pip install` recent boto3. `7.0` (Python 3.11/3.12) replaces the EOL builder and can install current boto3 (1.44.x requires Python 3.10+). |
| 4 | `solutions/cloudtrail/cloudtrail_org/layer/boto3/package.txt` | pin `boto3;1.44.23`, plus the version in the layer `Description` (`templates/sra-cloudtrail-org.yaml`) | Refreshes the vendored boto3 layer so Amazon Inspector reports no stale-dependency findings. The layer's S3 key is static, so CloudFormation publishes a new LayerVersion only when the `Description` changes. Re-pin and bump both on each sync. |
| 5 | all 30 CloudFormation templates that grant `logs:*` on `log-group:<LG>:log-stream:*` (check: `python3 scripts/vynyl/check_log_group_arns.py`); `solutions/iam/iam_password_policy/templates/sra-iam-password-policy-main-ssm.yaml` `pSRASolutionVersion` `v1.2`→`v1.3` | add the bare `log-group:<LG>` ARN beside every `log-stream:*` resource; bump the password-policy solution version | From **2027-04-26** CloudWatch Logs authorizes `CreateLogGroup` against the log-group ARN, so stream-only grants stop working. Upstream has no fix yet. The version bump changes the `sra-iam-password-policy` StackSet `Description`; without it the StackSet keeps the same `TemplateURL` and member accounts never pick up the new template. |
| 6 | `easy_setup/templates/sra-easy-setup.yaml` `rCodeBuildRole` | add `lambda:UpdateFunctionCode` (on `function:sra*`) and `cloudformation:GetTemplateSummary` (on the staging-bucket stack only) | Every re-stage needs both. `stage_solution.sh` runs `aws lambda update-function-code` for each deployed solution Lambda, and the buildspec's `aws cloudformation deploy` calls `GetTemplateSummary` when the staging-bucket stack already exists. Upstream grants neither, so orgs had hand-added them, which made `sra-codebuild-role` show as drifted. The root update replaces those hand edits. CloudTrail showed no re-stage calls to `lambda:UpdateFunctionConfiguration`, so it was left out. |

The five active patches (#2–#6) are **org-agnostic**: no account IDs and no region pins. Confirm with:
`git diff 0b246fc vynyl-sra-base -- aws_sra_examples/`

---

## Deploying a new (non-CT) org

1. **Prereqs:** AWS Organizations with all-features; a delegated **Security/Audit** account and a
   **Log Archive** account; admin access to the **management** account; this fork is **public**
   (CodeBuild clones it with no credentials) and keeps the repo name
   `aws-security-reference-architecture-examples`.
2. **Deploy `easy_setup`** (`aws_sra_examples/easy_setup/templates/sra-easy-setup.yaml`) into the
   management account's home region, with parameters set for the org, and critically:
   - `pRepoURL = https://github.com/VYNYL/aws-security-reference-architecture-examples.git`
   - `pRepoBranch = vynyl-sra-base`
   - `pControlTower = false`
   - Per-solution flags (`pDeploy<Service>Solution`) for what you want.
3. **Security Hub gotcha:** Security Hub's nested stack only deploys when
   `(pDeployConfigManagementSolution ∈ {Yes, "Already Deployed"}) AND pDeploySecurityHubSolution = Yes`.
   If AWS Config already records in the management account, set
   `pDeployConfigManagementSolution = "Already Deployed"`. Setting only `pDeploySecurityHubSolution=Yes`
   is a **silent no-op**.
4. **Region scope** is the main Security Hub cost lever. Security Hub defaults to **governed regions only**
   (its `pControlTowerRegionsOnly` default is `true`, unset by easy_setup). GuardDuty defaults to **all**
   enabled regions (`pGuardDutyCustomerGovernedRegionsOnly=false`); set it `true` to scope GuardDuty to
   governed regions too (do this if you also plan region-blocking SCPs).
5. **Cost:** GuardDuty + Security Hub have recurring cost; GuardDuty includes a **30-day free trial** per
   account/region — measure actuals before committing.

---

## Operational playbook (this is NOT a normal CloudFormation stack)

- **Use `aws cloudformation update-stack`, NOT change sets.** Nested CloudTrail/Config templates use
  cross-account `{{resolve:secretsmanager}}` references that **fail at change-set creation** but resolve
  fine on a direct `update-stack`. (You lose pre-execute diff review; rely on known param deltas + rollback.)
- **CodeBuild does NOT auto-run on stack updates.** Its custom resource has a static `ServiceToken`, so it
  fires only at stack **creation**. To (re)stage solution artifacts you must run it explicitly:
  ```bash
  aws codebuild start-build --project-name sra-codebuild-project --region <home-region>
  # stage a specific branch/commit without changing the stack:
  #   --environment-variables-override name=SRA_REPO_URL,value=<git-url>,type=PLAINTEXT \
  #                                    name=SRA_REPO_BRANCH_NAME,value=<branch-or-sha>,type=PLAINTEXT
  ```
- **Lambda layer/code S3 keys are static** → re-staging overwrites the zip but CloudFormation publishes
  **no new LayerVersion** for already-deployed solutions. To force a vendored-dependency refresh, bump the
  `AWS::Lambda::LayerVersion` `Description` (immutable resource) so a new version is published.
- **"Only X changes" is not achievable.** Any parent `update-stack` re-evaluates nested stacks and
  re-publishes Lambdas; foundational stacks (Config, etc.) show as `Modify` even with identical templates.
  Benign, but expected.
- **Security Hub = "Security Hub CSPM"** (classic standards/posture). The newer **AWS Security Hub
  (HubV2 / exposure findings)** is a separate product, **not** deployed by SRA (manual `enable-security-hub-v2`).

---

## Recovery runbook

**Stuck `UPDATE_ROLLBACK_FAILED` from a deeply-nested custom resource** (e.g. CloudTrail Lambda):
`--resources-to-skip` accepts only one nesting level and `continue-update-rollback` can't run on child
stacks. Instead **make the rollback succeed**: patch the failing Lambda's code out-of-band
(`aws lambda update-function-code` with a fixed zip), then `aws cloudformation continue-update-rollback`
on the root (no skip). The next proper deploy from the branch reconciles the code.

**GuardDuty enablement fails ("Check members failure", or delivery StackSet errors):** failed attempts
leave **orphans** that block retries. Before retrying, clean up **all** of them, org-wide, in the enabled regions:
- Standalone member-account **detectors** (no admin) — `aws guardduty list-detectors`/`delete-detector` in
  each member account. Verify they're today's artifacts via `get-detector` `CreatedAt` before deleting.
- The **delivery S3 bucket** (`sra-guardduty-org-delivery-<logarchive-acct>-<region>`) in Log Archive — empty + delete.
- Orphaned **delivery KMS keys** ("SRA GuardDuty Delivery Key", no alias/grants) — these go to
  `PendingDeletion` automatically; they hold no retained data (failed attempts never export findings).
- Confirm no GuardDuty org admin remains (`list-organization-admin-accounts`).

---

## Maintenance

- **Base is `0b246fc`** (upstream `main` as of 2026-12-10). Earlier bases: `a00e4de` (2026-09-04), then `f3c57b7` (before CT 4.0).
- **Adopting upstream updates is a deliberate, tested upgrade** — not a merge side-effect: rebase these
  fixes onto the new base, run the CI gate, test-deploy on one org, validate Config/CloudTrail delivery,
  then repoint deployments. Don't `git merge` this branch into `main`.
- **CI gate:** `mypy`, `flake8`, `ruff check`, `complexipy --failed`, `isort --check` (all on `aws_sra_examples`), `pytest tests`,
  and `python3 scripts/vynyl/check_log_group_arns.py`. Name fork tests `tests/**/test_vynyl_*.py` so that rebases never conflict with upstream test files.
- **Known gate noise:** `black --check` reports upstream files; upstream CI treats it as non-blocking. Do not reformat upstream
  files in this fork. `markdown-link-check` fails when YouTube rate-limits it (HTTP 429).
- **Don't run `uv` in the repo root:** it creates `.venv`, which hides Poetry's environment.

### Upstream sync history

| Date | New base | What came in | Non-CT impact |
|---|---|---|---|
| 2026-10-13 | `a00e4de` | EventBridge Rule → **EventBridge Scheduler** (`bc58a89`; 11 solution templates get an `AWS::Scheduler::Schedule` + IAM role, new `pScheduleExpressionTimezone` param). **CT 4.0 compat** (`5b339b6`; Landing Zone API fallback, auto-discovered Config bucket, `ssm:ListTagsForResource` in easy_setup). Shield Advanced role trust fix (`f22488d`). CI-only: pylic `--allow-extra-safe-licenses`, `actions/cache@v5`. | Scheduler change is a **resource replacement** in every solution stack on next update (exec role is `AdministratorAccess`, no permission gap). CT 4.0 path falls back to the old hardcoded bucket name in non-CT orgs, so behavior unchanged. Rebase was conflict-free; all 4 patches still needed. **Tested on OCR 2026-10-13:** `update-stack` reached `UPDATE_COMPLETE` in ~4 min, 4 Scheduler schedules created (`rate(7 days)`, UTC), event-pattern rules kept, 7 solution Lambdas + CloudTrail layer refreshed, no Lambda errors. Observed: the `sra-management-account-parameters` Lambda did **not** refresh (static S3 key, no property change) so the new `/sra/control-tower/config-delivery-bucket-name` SSM param is not written — harmless for non-CT orgs; bump its code key/description if ever needed. |
| 2026-12-11 | `0b246fc` | 253 upstream commits. **IAM and data-plane scoping**: the Config delivery bucket gets `aws:SourceOrgID` on its Config grants, `DenyExternalPrincipals`, `DenyIncorrectKmsKey`, `DenyUnencrypted*` and `BucketOwnerEnforced` (`f30fc86`, `e93c74c`), and the Config KMS keys and SNS topic are scoped to the org. The GuardDuty findings bucket admits only the delegated-admin detector (`469ffc2`). Lambda roles are narrowed in many solutions. GuardDuty member checks were rewritten (`501e3fc`, `7ce426a`), and the CloudTrail ARN fix landed upstream (`98971a4`). Inline Lambdas no longer log whole events. Upstream added a pytest suite, plus ruff and complexipy in CI. | No resource replacements across the templates a typical non-CT deployment runs. Patch #1 and the pylic change were dropped, #2 shrank, and #3–#6 were kept; the patch-5 cherry-pick had no conflicts. Before deploying, check that every Config delivery channel in every account and Region uses exactly the KMS key ARN the bucket StackSet passes, or delivery stops after the update. Also check that no principal outside Log Archive reads the Config bucket. **Tested on OCR 2026-12-11:** `update-stack` reached `UPDATE_COMPLETE` in ~5.5 min. Five StackSets updated: the Config delivery KMS key, delivery bucket, SNS KMS key and SNS topic, plus the GuardDuty delivery bucket. A forced `deliver-config-snapshot` returned SUCCESS in four account/Region pairs; the trail kept delivering, GuardDuty kept `PUBLISHING`, and delegated admins did not change. CloudTrail boto3 layer v1.44.23 was published. Not propagated (template changed, but its StackSet's URL and params did not): the GuardDuty delivery-key policy scoping and the GuardDuty configuration-role narrowing. Both are hardening only; add a revision param if wanted. No solution Lambda was invoked by the update (no custom-resource property changed). |
- The patched bugs are genuine upstream defects; `aws-samples` doesn't accept PRs, but filing GitHub
  **issues** could get them fixed upstream and shrink this fork's maintenance burden.
