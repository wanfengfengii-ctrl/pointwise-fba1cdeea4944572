# 公益讲堂双路字幕问答服务

入口志愿者收集听众纸单，场务登记，主持确认同问答复。大厅和候场各自装载固定播单，按本路进度出字。散场后场务凭两路收台流水核对实际回答，负责人可以读回冻结的未答目录。

## 运行

在项目根目录使用 Python 3.11。运行依赖均为标准库。

```sh
python3 -B check_project.py
python3 -B -m samples.replay
```

完整回归入口 `check_project.py` 由控制台随项目提供。`python3 -B -m unittest discover -s tests -t . -v` 可直接发现同一组 unittest。演示使用独立临时目录。需要保留自己的样例库时，可运行 `python3 -B -m samples.replay --directory sample-run`，并对该目录重复执行。样例逐项用业务原号办理，已经存在的不同内容会产生冲突，既有记录保留。`samples/old_round.json` 保存可重放的旧场输入与独立核对口径。

也可在三个终端启动服务，数据库路径应各自独立。每个实例监听 `127.0.0.1`，启动行返回实际端口。`--port 0` 可让系统选择端口。字幕实例通过 `--round` 选择此时办理的场次。关闭后按原库路径启动可继续办理，库用途和字幕路号需与原配置相符。

```sh
python3 -B -m issue.host_http --db host.sqlite3 --port 8100
python3 -B -m display.lane_http --db hall.sqlite3 --lane hall --round charity-01 --port 8101
python3 -B -m display.lane_http --db waiting.sqlite3 --lane waiting --round charity-01 --port 8102
```

## JSON HTTP 接口

所有接口使用 POST 和 UTF-8 JSON 对象。标识和正文为非空白字符串，正文原样保存。纸单原号和答复号在场内作用。`hall` 为大厅，`waiting` 为候场。位置和实显序从 1 起，空流水的截止序为 0。

| 主持台路径 | 请求字段 | 成功响应 |
| --- | --- | --- |
| `/open` | `round_id` | `round_id, accepting` |
| `/submit` | `round_id, question_id, text` | `round_id, question_id, sequence, text` |
| `/questions` | `round_id` | `questions`，按受理序排列的受理件 |
| `/confirm` | `round_id, answer_id, question_ids, text` | 正式正文及按受理序排列的成员 |
| `/cutoff` | `round_id` | `round_id, accepting` |
| `/publish` | `round_id, signing_id` | `round_id, version, manifests`，`manifests` 按路索引 |
| `/reconcile` | `round_id, folio_id, closes` | `status, missing_lanes, folio` |
| `/read` | `round_id, folio_id` | `folio`，未封存时为 `null` |

| 字幕台路径 | 请求字段 | 成功响应 |
| --- | --- | --- |
| `/install` | `round_id, lane, manifest` | `round_id, lane, version, installation_id, start_position` |
| `/emit` | `round_id, lane, dispatch_id` | 本路首执 |
| `/cite` | `round_id, lane, dispatch_id, request_id` | 援引首执，缺对厅依据时返 202 |
| `/receipt` | `round_id, lane, dispatch_id` | `receipt`，无首执时为 `null` |
| `/close` | `round_id, lane, close_id` | 完整收台件 |

`manifest` 直接取签发响应 `manifests[lane]`，其中 `dispatches` 依播单顺序排列，每项保存 `dispatch_id, position, answer_id, text, question_ids`；配置了援引时另带 `reference`。派发号是完整字符串，调用者应原样传回。首执保存 `round_id, lane, version, dispatch_id, sequence, answer_id, text, question_ids`，援引项另带 `display_kind`（`body`/`reference`）与 `reference_basis`。收台件包含 `round_id, lane, version, close_id, cutoff, receipts`，有未清偿正文承诺时另带 `body_commitments`，原样放入 `/reconcile` 的 `closes` 数组。可分批交回，也可传空数组查欠路。`pending` 表示待核，`sealed` 表示已封存。封存件中的 `closes` 按路索引，`coverage.lanes` 记录各路 `answered` 和 `unanswered`，`coverage.round_unanswered` 记录全场未答原号。

两台字幕台通过各自数据库同目录下的 `lane-endpoint.<round>.<lane>.json` 端点文件发现对厅回环端口，无需额外启动参数；两台库放在同一目录即可互通，分别启停或按原库路径重开后端点会重新登记。援引细则见 `LANE_REFERENCE.md`。

HTTP 400 返回输入、场路或证据格式错误，404 用于请求的场次、装载或播单不存在，409 用于业务资格或原号冲突。错误体提供 `error`，例如 `question_conflict`、`member_claimed`、`out_of_order` 和 `lane_closed`。复盘核验交回件与固定播单的场、路、版本、连续实出前缀及全文出处。交回渠道由场务控制，服务面向本机运行。

## 业务顺序

1. 场务开场，按纸单原号登记。同号同文复领原序，异文拒绝。截止后仍可复领旧单。
2. 主持提交一份工作稿确认。成员属于同场且未被其他正式答复占用，正文和成员一起固定。确认重投按成员集合比较，成员输出按受理序排列。
3. 截止后首次签发。每组以成员中的最早受理序定播单位置。两路领用件共用答复和问题出处，各自的派发号不同。已签发场后续确认的答复仍是正式编答，播单沿用首版。
4. 两路各自装载，逐项提交本路派发号。同清单复装保持进度。每次首发一起保存首执和完成位置。重投已办派发、查询首执、收台后复领都沿用原实显事实。
5. 各路可以短播、零出字或全播后收台。首封固定实际截止序及完整流水。场务按同一复盘号补齐两路。分路覆盖取该路已核首执的原问题并集，场次覆盖取两路并集，未答目录以受理名册减去相应覆盖。即使已经签发，未实际展示也不计覆盖。封存后重开主持台仍可直接按原号读回。
