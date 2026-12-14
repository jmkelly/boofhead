# OpenCode Go model access for Boofhead

Scope is this repo. Nothing here is a global Paseo or pi setting.

Probed on 2026-12-13 with the script at the bottom of this file. The `opencode-go`
workspace (`wrk_01KSVQZW3YXF5BR4JKWE89XXZG`) disables most models behind a `403
permission_error`. Re-probe before trusting this table.

## Preferred, in order

| Model | `create_agent` provider | `thinkingOptionId` |
| --- | --- | --- |
| DeepSeek V4.1 Flash | `pi/opencode-go/deepseek-v4.1-flash` | `low`, `high`, `max` (default `high`) |
| Hy4 flash | `pi/opencode-go/hy4-flash` | `off`, `high` only |
| SubQ Savant 1.4 Free | `pi/opencode-go/subq-savant-1.4-free` | `low`, `high`, `max` (default `high`) |

## Re-probed on 2026-12-13

`deepseek-v4-pro`, `qwen4-max`, `glm-5.4`, and `minimax-m4` return
`permission_error`. `deepseek-v4.1-flash`, `hy4-flash`, and `step-5` answered
the `pi` CLI probe, but Paseo's `create_agent` denied `step-5`. The only model
trusted for subagents is DeepSeek V4.1 Flash at `max` thinking. Probe through
`create_agent`, not only through `pi`, before briefing a heavy beat.

Kelso mode's own default agrees. Use the parent agent's model unless the task says
otherwise, and reach for DeepSeek V4.1 Flash when unsure.

## Also allowed

`beam-contributor`, `glm-5.3`, `glm-5.3-flash`, `hy4`,
`iceman-contributor-free`, `longcat-2.5`, `mimo-v2.6-flash`, `mimo-v2.6-pro`,
`minimax-m3`, `minimax-m3.1-flash`, `minimax-m4`, `muse-ember-1.1-free`,
`muse-spark-1.3-contributor`, `qwen3.8-flash`, `qwen3.8-max`, `step-5`.

The pro and max tier models here are heavier than the preferred three. Reach for one
when the task is genuinely hard rather than routine.

## Denied

`claude-haiku-5-5`, `gemini-4-argon`, `gpt-5.6-luna`, `gpt-6-luna`, `grok-4.7`,
`kimi-k3`, `kimi-k3.1-pro`, `muse-spark-1.2-contributor`, `qwen3.7-plus`.

Access is an owner or admin setting at
<https://opencode.ai/console/wrk_01KSVQZW3YXF5BR4JKWE89XXZG/go?models=1>. A fresh `403`
means the workspace allow list changed.

## Re-probing

`pi` sometimes reports a denial on stdout with a nonzero exit rather than as a provider
error, so match on the text.

```bash
out=$(timeout 45 pi --model "opencode-go/deepseek-v4.1-flash" --no-tools --no-session \
  -p "reply with exactly: ok" 2>&1 | tail -3 | tr '\n' ' ')
case "$out" in
  ok*) echo "OK";;
  *permission_error*) echo "DENY";;
  *) echo "ERR :: ${out:0:80}";;
esac
```
