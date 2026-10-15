# 最佳Whisper权重与Robust全局CTC对照

四场dev真实重跑完成：Whisper WER由38.0598%降至30.0305%，但Robust候选覆盖由7658/13307（57.5487%）降至8195/16135（50.7902%）。候选与其ASR来源窗无交集的病例由19降至2，最大间隔54.8975→10.1025秒；自动参考时间长尾减少，仍有明显异常。这些结果不支持“所有对齐质量全面改善”或切换默认服务。

完整脱敏数字、原19与新2的独立词ID/来源窗索引、全部运行/独立证据SHA见[summary](ft-native-robust-global-v1.summary.json)；协议和命令见[实验README](meettrace_ft_alignment/README.md)。真实词面、参考、字符路径、音频和HTML仅在ignored `Dataset/runs/ft-alignment/`。

## 不变条件与真实控制

执行freeze为`1da86ae9e90db2ed17beb6669ea4089b299c027f`，直到ASR、smoke、full、diagnose全部完成保持clean。独立包不修改任何旧ASR/alignment/audit/source/Robust/finetune执行源码、JSON或wrapper。原ASR/native政策、212个原30秒非重叠PCM窗（38/53/54/67）、4场16k mono Array1-01音频和English评分器不变；仅换首轮已选epoch1/update66权重，未再训练、调门槛、下载模型或访问test。

FT权重SHA为`4d2079013bf3f41bea2bb296b73552fd2c093bc5f3e71a8a8c5be23037939bc0`，版本`whisper-small-ft-native-e7c728a8c927b99fae919b488c4bd926`。严格绑定旧训练run、全部checkpoint文件/manifest/config/model与123个历史输入/源码/报告文件。新FP16/eager推理真正执行四场212窗；除明确计时字段外，四份完整prediction（文字、raw generation、native segments及模型身份）精确复现旧epoch1评估，未复制旧预测冒充重跑。

Robust固定`facebook/wav2vec2-large-robust-ft-libri-960h@5d28473cc25ef7b338c9f731fe55626c4b082f58`，权重SHA`01da1b7f46934191dc10ec3891878c537a634d1daf591a4e3c41133ba8173f08`。F32 CUDA/eager/eval、官方processor/vocab、完整all-one attention mask、deterministic/TF32off、RF400/stride320、26秒core±2秒声学窗、全局CTC及全部posterior/时长/blank门槛不变。没有source裁窗主对照，也没有把source窗作为质量门槛制造偏移归零。

四场fresh emissions总314673帧/32字表，逐数组dtype/shape/log_probs（log-softmax）/centers精确等于原Robust全局缓存。每场同一份fresh概率先重跑原native文字，全部13307公开词、字符诊断、CTC score/resources精确复现，再对FT文字全局对齐。主审另重放全部双臂路径并独立重算字符posterior/peak/occupancy/internal blank/时间/gates；真实GPU预选a/source8、d/source59重解码也精确一致，整场a的43次forward hook验证F32 CUDA/all-one mask及全部55692帧数组。strict loading四列表均空；没有随机补权重或fallback。

四场全部audio-only ASR及两臂global结果发布并验证后，独立diagnose才读reference正文；末端再次校验所有source/ASR/FT路径后最后发布成功摘要。2539份私有JSON/HTML/PCM均有SHA，2503份PCM由主审逐样本对比原录音。六份只读独立proof的SHA在脱敏summary中，原件未修改。未作主观听音；same-model greedy逐词/字符/时间精确复现旧结果及8450/16390错误，仅为控制，不是独立gold。

## ASR与候选分母

| 指标 | 原native文字 | 最佳FT文字 |
| --- | ---: | ---: |
| WER errors / reference tokens | 6238 / 16390 | 4922 / 16390 |
| S / D / I | 2062 / 3608 / 568 | 2373 / 1345 / 1204 |
| raw Recognition词 | 13307 | 16135 |
| 评分规范化hypothesis tokens | 13350 | 16249 |
| 支持词 / unsupported | 12980 / 327 | 16022 / 113 |
| normalized字符 / CTC labels含分隔符 | 52161 / 65137 | 62578 / 78596 |
| 候选 / failed | 7658 / 5649 | 8195 / 7940 |
| 候选 / raw | 57.5487% | 50.7902% |
| 候选 / supported | 58.9985% | 51.1484% |

WER改善8.0293个百分点；删除减少2263，但替换增加311、插入增加636。raw词数增加2828，候选仅增加537，候选比例下降6.7585个百分点。空source窗保留原212窗编号，不能因删除空窗重编号。raw词和评分token分母不同是冻结normalizer会拆分部分标点形式；不能混用。

| meeting | native候选/raw | FT候选/raw | native WER | FT WER |
| --- | ---: | ---: | ---: | ---: |
| ES2011a | 957 / 2167 | 968 / 2790 | 46.6855% | 51.2126% |
| ES2011b | 2321 / 3671 | 2417 / 4405 | 33.6584% | 26.2029% |
| ES2011c | 2389 / 3687 | 2638 / 4531 | 34.1724% | 23.0543% |
| ES2011d | 1991 / 3782 | 2172 / 4409 | 41.9184% | 29.7023% |

四场候选/raw比例均下降，ES2011a的WER也变差；不能只呈现候选总数增加或corpus WER改善。失败原因可重叠：native→FT的low_character_posterior为5282→7820，low_character_peak为4235→6633，long_internal_blank为293→154，long_word_span为52→33，unsupported为327→113。失败仍双null；没有把raw失败路径当公开词时间。原native与FT各保留1个possible token-cap窗；native segment越出其输入窗计数58→48，粗segment不能当词级时间。text-only/no-timestamp微调与timestamp-enabled native推理的错配风险继续保留。

## 来源窗异常与全部病例

| 指标 | native | FT |
| --- | ---: | ---: |
| 候选与来源窗无交集 | 19 / 7658（0.2481%） | 2 / 8195（0.0244%） |
| 最大gap秒 | 54.8975 | 10.1025 |
| gap ≤.1 / (.1,1] / (1,5] / (5,30] / >30 | 4 / 6 / 3 / 3 / 3 | 0 / 0 / 1 / 1 / 0 |
| 分会议a/b/c/d异常数 | 4 / 2 / 3 / 10 | 2 / 0 / 0 / 0 |

无交集沿用`end<=source_start`或`start>=source_end`，含边界相触gap0。FT仍有ES2011a/source13的`asr-000665`（gap1.1975秒）及source25的`asr-001746`（gap10.1025秒）。这些ID只在FT臂内有意义，不能与native同名ID冒配。原19全部保留原ID，按原source_index展示新窗完整文字和所有raw路径（可为空），不声称原词逐一“修好”。

每个原19及所有新2病例均独立展示source完整PCM/文字/raw失败链、landing±2秒原PCM及两处自动ref/greedy上下文，54.9秒落点不依赖matched tail抽样碰巧覆盖。全部>1秒自动参考尾部（raw和candidate、global和native-local）及matched-reference PCM另列；保留所有失败与不利案例，无人工挑选删减。

## 自动参考时间一致性

每臂独立做global和native-local lexical edit path；稳定参考键为meeting、原speaker/event index及该event normalize后的token index，重复token实例不合并。跨不同ASR不按相同hypothesis ID或zip位置比较。参考时间为AMI上游自动对齐，重复词/editpath可误配；以下是自动一致性，不是人工准确率，候选subset变化必须同时解读。

| scope / pool | native count | FT count | native P90秒 | FT P90秒 | native >1 / >2秒 | FT >1 / >2秒 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| global raw | 10701 | 12540 | .2775 | .2425 | 303 / 185 | 222 / 132 |
| global candidate | 7233 | 7817 | .1725 | .1325 | 64 / 28 | 24 / 3 |
| native-local raw | 10778 | 12518 | .2775 | .2425 | 308 / 183 | 217 / 127 |
| native-local candidate | 7263 | 7804 | .1675 | .1325 | 65 / 30 | 22 / 2 |

各pool实际行池化，未平均会议百分位；完整count/distinct、median/P90/max、≤.2/≤1/>1/>2、overlap和zero-reference计数均在summary。FT global candidate最大误差仍26.8525秒、native-local仍18.2925秒；FT raw最大28.7775/29.9875秒。候选覆盖下降、可配对词增多与尾部减少是并存结果，不能把候选选择当总体时间准确率。

| 稳定参考配对候选覆盖 | global | native-local |
| --- | ---: | ---: |
| 共同参考token | 6885 | 6914 |
| 新增参考覆盖 / 丢失参考覆盖 | 932 / 348 | 890 / 349 |
| 共同池native >1 / >2秒 | 33 / 13 | 33 / 13 |
| 共同池FT >1 / >2秒 | 15 / 1 | 15 / 1 |
| 新增FT池 >1 / >2秒 | 9 / 2 | 7 / 1 |
| 丢失native池 >1 / >2秒 | 31 / 15 | 32 / 17 |

共同池FT最大仍18.2925秒；global新增覆盖最大26.8525秒。大部分共同参考token时间基本不变（midpoint-change median约1.4e-14秒/P90约1.1e-13秒，浮点量级），少数最大变化22.64/20.18秒。新增/丢失指参考配对候选覆盖，不能称跨ASR的“同一词新增/丢失”；其selection/editpath歧义完整保留。

## 交付与复现限制

本地690测试通过、2项Windows链接权限skip；新增17项原创离线PCM/logits/stub测试，47项infra通过，依赖/checker/diff验证通过。CI不安装torch或运行GPU/真实数据；真实控制由上述独立证据支撑。RTX5090、torch2.10.0+cu128/transformers4.57.6/safetensors0.7.0/numpy2.3.4；不把并行复验期间耗时作跨任务性能结论。

后续报告提交与main HEAD不同于测量freeze。历史产物的严格载入/诊断需要检出clean `1da86ae`及原Dataset绑定；不在报告HEAD上伪装旧执行HEAD。`Dataset`产物不会随Git克隆获得。默认ASR、对齐v1、HTTP queued/vad与`health.processing_ready=false`、19公共schema保持；本轮不是test结果或端到端完整系统。
