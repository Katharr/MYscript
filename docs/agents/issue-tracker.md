# GitHub Issues

使用 `gh` 读写工单和需求规格。每次会话首次创建工单前，运行
`gh repo view --json nameWithOwner`，若目标与 `Katharr/MYscript` 不符，先向用户确认。

- 发布工单用 `gh issue create --title "..." --body "..."`。长正文可用 `--body-file`。
- 读取工单用 `gh issue view <n> --json number,title,body,labels,comments`。
- 查询用 `gh issue list --state open`，可加 `--label` 筛选。
- 创建子工单加 `--parent <parent>`。已有工单用 `gh issue edit <parent> --add-sub-issue <child>`。
- 登记依赖用 `gh issue edit <child> --add-blocked-by <blocker>`。
  用 `gh api repos/{owner}/{repo}/issues/<n> --jq .issue_dependencies_summary.blocked_by`
  查看未关闭的阻塞项数量。全部关闭后才可开始。
- 无法使用原生关系时，在正文顶部写 `Part of #<parent>` 或 `Blocked by: #<n>`。
- 标签按 `triage-labels.md` 映射，用 `gh issue edit <n> --add-label "..."` 或 `--remove-label`。
- 关闭前先用 `gh issue comment <n> --body "..."` 说明原因，再用 `gh issue close <n>`。

**PRs as a request surface: no.**

外部 PR 默认不进入工单分诊队列。编号有歧义时，先用 `gh pr view <n>` 核实类型。

## Wayfinder

用 `wayfinder:map` 标记主工单，子工单按类型标记 `wayfinder:research`、
`wayfinder:prototype`、`wayfinder:grilling` 或 `wayfinder:task`。
按主工单顺序选取首个未关闭、无人认领且无未关闭阻塞项的子工单。
用 `gh issue edit <n> --add-assignee @me` 认领。
完成后评论并关闭，在主工单的 `## Decisions so far` 下补充结论和链接。
