# 让它自己跑（launchd 定时）

**为什么需要这个**：我在一次回合里做完一段就停手，下一条指令要等你发。想要「没人按按钮也继续」，就得让系统定时叫我干活。

## 一、这个脚本能自己干的和不能自己干的

| 能自己干（定时跑，不用人） | 不能自己干（还是要 AIP 在一个回合里写） |
|---|---|
| 查 `_real/` 有没有主表与明细 | 写判断类文档（G0 结论、口径决定） |
| 数据到了就跑完 D08：认列名 → 回填 → 复算 → 出 `基线表_真数据_日期.xlsx` | 与人开会、签字、发邮件 |
| 没到就在站会记一行「未回收」，一天只记一次 | 改脚本逻辑、改口径 |
| 跑 `g0_precheck.py`，把红项写进日志 | 决定「要不要降级 / 要不要停」 |
| 有改动就提交；带 `--push` 时推到 origin/main | —— |

也就是说：**规则一条条写死的部分能全自动；需要判断的部分不能。** 说「全自动干完整个项目」不成立，能做到的是「没人看的时候也不断档」。

## 二、装（三条命令，跑一次就长期有效）

```bash
cd "/Users/tom/work/Agent builder/ai-program"
chmod +x assets/daily_tick.sh
cp assets/launchd/com.aip.aflow.daily.plist ~/Library/LaunchAgents/
launchctl load ~/Library/LaunchAgents/com.aip.aflow.daily.plist
```

每天 09:05 与 18:05 各跑一次。日志在 `docs/automation/`：
- `YYYY-MM-DD.log`：脚本自己写的
- `launchd.out.log` / `launchd.err.log`：系统抓的

## 三、卸

```bash
launchctl unload ~/Library/LaunchAgents/com.aip.aflow.daily.plist
rm ~/Library/LaunchAgents/com.aip.aflow.daily.plist
```

## 四、先手动验一次（推荐）

```bash
bash assets/daily_tick.sh --dry            # 今天，看它会做什么，不提交
bash assets/daily_tick.sh --as-of 2026-12-16 --dry   # 演练 12-16
```

## 五、注意

- plist 里写死了绝对路径 `/Users/tom/work/Agent builder/ai-program`；换目录要改。
- `--push` 已在 plist 里开着：定时任务会自动提交并推 origin/main。不想要就删 plist 里那一行。
- 脚本不碰 `_real/` 里的文件内容，只读；产出写到 `assets/`。
- 数据没到时不写假数据，只在站会记「未回收」。
