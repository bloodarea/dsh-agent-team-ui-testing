    function TargetEnvSwitch(props) {
      const [on, setOn] = React.useState(props.checked === true);
      const controlled = typeof props.onChange === 'function';
      const title = props.title || (props.disabled
        ? '当前不可启用'
        : controlled ? '仅筛选当前页面显示的目标' : '前端预览：启用状态暂不保存');
      return h('label', {
        className: 'uts-switch',
        title,
        'data-uts-switch-busy': props.busy ? 'true' : 'false',
      },
        h('input', {
          type: 'checkbox',
          role: 'switch',
          className: 'uts-switch-input',
          'aria-label': props.label,
          checked: controlled ? props.checked === true : on,
          disabled: props.disabled,
          onChange: (event) => controlled ? props.onChange(event.target.checked) : setOn(event.target.checked),
        }),
        h('span', { className: 'uts-switch-track', 'aria-hidden': true }, h('span', { className: 'uts-switch-thumb' })));
    }

    function TargetEnvCard(props) {
      const target = props.target || {};
      const configReady = props.configReady === true;
      const busy = props.busy === true;
      const providerSupported = target.state === 'supported';
      // 可启用 ≠ 已能执行：`preview`（纯视口已接入、无 Agent 执行适配器）也允许用户单独启用/停用这个
      // 运行环境——Host 的纯视口门禁（如 /blender/frame）读的正是这个开关值。
      const providerSwitchable = providerSupported || target.state === 'preview';
      // 未实现卡片左槽位的灰色占位：工程未支持 vs 还没接入，措辞不混用。
      const stateText = target.state === 'preview' ? '纯视口' : target.state === 'unsupported' ? '未支持' : '未接入';
      // 总闸（目标环境）与分开关（运行环境）是两层：分开关只在总闸打开时才可操作，
      // 但关闭总闸不会改写各 provider 已保存的值。
      const masterEnabled = props.masterEnabled === true;
      const providerCurrent = props.providerCurrent === true;
      const switchDisabled = !providerSwitchable || !configReady || busy || !masterEnabled;
      const switchTitle = !providerSwitchable
        ? '当前运行环境未实现，不能启用'
        : !configReady
          ? (props.configError || '宿主配置不可用，无法提交启用状态')
          : busy ? '正在提交到宿主…'
            : !masterEnabled ? '目标环境总开关已关闭：已保存的开关值保留，重新打开后恢复'
              : target.state === 'preview'
                ? '提交到宿主（纯视口：可读画面、可标注截图；同一目标环境只启用一种运行环境）'
                : '提交到宿主（同一目标环境只启用一种运行环境，打开这个会自动关闭其它）';
      return h('div', {
        className: 'uts-item',
        'data-uts-target': target.id,
        'data-uts-provider': target.id,
        'data-uts-provider-state': providerSupported ? 'supported' : providerSwitchable ? 'preview' : 'disabled',
        'data-uts-provider-current': providerCurrent ? 'true' : 'false',
        'data-uts-state': target.state,
        'data-uts-node': 'target',
      },
        h('div', { className: 'uts-card' },
          h('div', { className: 'uts-card-head' },
            h('span', { className: 'uts-card-title' },
              h('span', { className: 'uts-card-name' }, target.name)),
            // 开关挪到卡片右上角：卡片里不再有“用户启用：”这类说明文字；
            // 「当前使用 / 未选中」也不再单独标一枚标签——开关本身就反映了启用状态。
            // （provider 仍是 Host 解析出来的单选值，只是不再在卡片上重复写一遍。）
            h('span', { className: 'uts-card-switch', 'data-uts-switch-provider': target.id },
              h(TargetEnvSwitch, {
                label: '是否启用运行环境：' + target.name,
                checked: props.providerEnabled === true,
                disabled: switchDisabled,
                busy,
                title: switchTitle,
                onChange: (next) => {
                  if (typeof props.onToggleProvider === 'function') props.onToggleProvider(target.id, next);
                },
              }))),
          // 说明统一压到两行（超出省略，完整文字在 title 里）：卡片不再因为说明多一行就高低不齐。
          target.note ? h('div', { className: 'uts-card-note', title: target.note }, target.note) : null,
          h('div', { className: 'uts-card-foot' },
            providerSupported
              ? h('span', { className: 'uts-tag uts-available-tag', 'data-uts-tag': 'supported', 'data-uts-available': 'true' }, '可用')
              : h('span', { className: 'uts-card-state', 'data-uts-card-state': target.state || 'planned' }, stateText))));
    }

    /**
     * 一个环境分组：默认收齐（用户 2026-11-07 要求），点分组标题展开/收起该环境的候选卡片。
     * 分组诊断按钮独立于展开状态；标题是 h4 里的 button（`aria-expanded`/`aria-controls`），
     * 卡片区域按需渲染为 region。
     */
    function TargetEnvGroup(props) {
      const group = props.group;
      const expanded = props.expanded === true;
      const regionId = 'uts-group-' + group.id;
      return h('div', {
        className: 'uts-group',
        'data-uts-group': group.id,
        'data-uts-expanded': expanded ? 'true' : 'false',
      },
        h('h4', { className: 'uts-group-heading' },
          h('button', {
            type: 'button',
            className: 'uts-group-toggle',
            'aria-expanded': expanded,
            'aria-controls': regionId,
            'data-uts-group-toggle': group.id,
            onClick: () => props.onToggle(group.id),
          },
            h('span', { className: 'uts-group-title' }, group.title),
            h('span', { className: 'uts-group-count' }, group.targets.length + ' 个目标'),
            h('span', { className: 'uts-group-chevron', 'aria-hidden': true }, h(IconChevron, null))),
          // 目标环境总开关：与上面的展开/收起是两个不同控件（不同节点、不同属性），
          // 关闭它只停用整块执行，不抹掉各运行环境已保存的开关值。
          h('div', {
            className: 'uts-group-env',
            'data-uts-env-switch': group.id,
            'data-uts-env-enabled': props.envEnabled === true ? 'true' : 'false',
          },
            h(TargetEnvSwitch, {
              label: '目标环境总开关：' + group.title,
              checked: props.envEnabled === true,
              disabled: props.configReady !== true || props.busy === true,
              busy: props.busy === true,
              title: props.configReady !== true
                ? (props.configError || '宿主配置不可用，无法提交启用状态')
                : props.busy === true
                  ? '正在提交到宿主…'
                  : '关闭后停用整块执行；各运行环境已保存的开关值保留',
              onChange: (next) => {
                if (typeof props.onToggleEnv === 'function') props.onToggleEnv(next);
              },
            })),
          group.targets.some(target => target.state === 'supported' || target.state === 'preview')
            ? h('button', {
              type: 'button', className: 'uts-diagnose-btn', 'data-uts-diagnose': group.id,
              'aria-label': '诊断 ' + group.title,
              onClick: event => openDiagnostics(group.id, event.currentTarget),
            }, '诊断')
            : null),
        expanded
          ? h('div', { className: 'uts-cards', id: regionId, role: 'region', 'aria-label': group.title },
              group.targets.length
                ? group.targets.map((target) => {
                    // 卡片只读 Host 配置（启用开关）与静态实现状态；六轴与 ③④ 在它自己的诊断页，
                    // 因此这里不再把 axes 传下去——同一事实只在一处渲染。
                    return h(TargetEnvCard, {
                      key: target.id,
                      target,
                      masterEnabled: props.envEnabled === true,
                      providerEnabled: props.providers ? props.providers[target.id] === true : false,
                      providerCurrent: props.currentProvider === target.id,
                      configReady: props.configReady,
                      configError: props.configError,
                      busy: props.busy,
                      onToggleProvider: props.onToggleProvider,
                    });
                  })
                : h('p', { className: 'uts-empty' }, '暂未接入'))
          : null);
    }

    function TargetEnvDiagnostics({ group }) {
      const [run, setRun] = React.useState(() => diagEmptyRun());
      const target = group.targets.find(item => item.id === run.provider) || { id: run.provider, name: run.provider };
      const isBlender = group.id === 'three-d';
      // Starting another run resets the state to idle; the provider the Host resolved last time is
      // still the subject, so keep it. Dropping it would blank `data-uts-diagnostics` (and the
      // fifth-node name) for the whole in-flight window.
      const providerRef = React.useRef('');
      if (run.provider) providerRef.current = run.provider;
      // readiness 只用于「就绪快照」时间戳与（没有 run 时的）六轴兜底，run 期间不轮询。
      const hostConfig = useHostConfig(null, 'global', {
        pollMs: run.phase === 'running' ? 0 : DIAG_POLL_MS,
        silent: true,
      });
      const state = hostConfig.state;
      const lastGoodRef = React.useRef(null);
      if (!state.error && state.revision !== null) lastGoodRef.current = state;
      const stateError = String(state.error || '');
      const live = stateError ? (lastGoodRef.current || state) : state;
      const abortRef = React.useRef(null);

      const startRun = React.useCallback(mode => {
        abortRef.current?.abort();
        const controller = new AbortController();
        abortRef.current = controller;
        const canApply = () => abortRef.current === controller && !controller.signal.aborted;
        let current = { ...diagEmptyRun(providerRef.current), phase: 'running', mode };
        setRun(current);
        startDiagnoseRun({
          environment: group.id, mode, signal: controller.signal,
          onEvent: event => {
            current = diagApplyEvent(current, event);
            if (canApply()) setRun(current);
          },
        }).then(() => {
          if (canApply() && current.phase !== 'finished') {
            setRun({ ...current, phase: 'finished', error: '诊断连接已结束，未收到本轮结论。' });
          }
        }).catch(error => {
          if (canApply()) setRun({ ...current, phase: 'finished', error: error.message || '诊断请求失败' });
        });
      }, [group.id]);

      React.useEffect(() => {
        startRun('observe');
        return () => abortRef.current?.abort();
      }, [startRun]);

      const model = diagRunModel(run, target, group.id);
      const rows = diagRunRows(run);
      const overall = model.overall;
      // 本轮还没有结论时（没跑过 / 没跑出结果）统一说 `待诊断` / `诊断未完成`，不用五态里的词。
      const runless = diagRunlessText(run);
      const activeStage = DIAG_STAGE_IDS.find((stageId) => (run.stagePhase || {})[stageId] === 'running') || '';
      // 胶囊文案（可见）与标题共用同一份文本：胶囊窄的时候悬停仍能看到全句。
      const overallText = run.phase === 'running'
        ? '诊断进行中 · 第 ' + (activeStage || '?') + ' 阶段'
        : (runless || (diagStateLabel(overall.status) + (overall.reason ? ' · ' + diagReasonLabel(overall.reason) : '')));
      const runBusy = run.phase === 'running';
      const canStart = run.axes?.enabled === 'true' || Boolean(run.error);
      const hasConnection = run.axes?.connection === 'ok';
      const runId = run.runId || '';
      const axesSource = run.axes
        ? DIAG_AXIS_ORDER.map((axisKey) => {
          const value = run.axes[axisKey];
          const status = typeof value === 'string' ? value : (value && value.status) || 'not-probed';
          // `run-end.axes.checks` is keyed by *check id* (`readonly-eval`, `target-list`), never by
          // axis: it is only evidence for the capability axis (which is what those checks measured).
          const rawChecks = run.axes.checks && typeof run.axes.checks === 'object' && !Array.isArray(run.axes.checks)
            ? run.axes.checks : null;
          return {
            axis: axisKey,
            status,
            reason: '来自本轮诊断',
            source: 'run',
            runId,
            checkedAt: run.finishedAt || null,
            checks: axisKey === 'capability' && rawChecks
              ? Object.fromEntries(Object.entries(rawChecks).map(([name, value]) => [name, { status: typeof value === 'string' ? value : String((value && value.status) || 'unknown') }]))
              : null,
            targetId: '',
          };
        })
        : target.id ? providerAxes(live, group.id, target.id) : environmentAxes(live, group.id);
      // 没有真正读过 readiness 时不要编一个时间（06:00 那种 epoch 文案会被当成真实读数）。
      const updatedIso = live.lastReadAt ? diagIsoAt(live.lastReadAt) : '';
      const runTimeIso = diagIsoAt(run.finishedAt || run.startedAt || 0);

      return h('section', {
        className: 'uts-diagnostics-body',
        'data-uts-diagnostics': target.id || '',
        'data-uts-diagnostics-group': group.id || '',
        'data-uts-diagnostics-state': target.state || '',
        'data-uts-diag-poll': String(DIAG_POLL_MS),
        'data-uts-diag-stale': stateError ? 'true' : 'false',
        'data-uts-diag-updated': updatedIso,
        'data-uts-run-id': runId,
        'data-uts-run-phase': run.phase || 'idle',
        'data-uts-run-mode': run.mode || '',
        'data-uts-run-source': run.axes ? 'run' : 'readiness',
      },
        h('p', { className: 'uts-page-desc', 'data-uts-diag-scope': 'run' }, isBlender
          ? '打开时检查 Blender 配置与版本。点击「开始诊断」可启动临时 Blender 实例并验证视口画面。'
          : '打开时检查当前选用的运行环境。点击「开始诊断」可启动所选浏览器并检查调试页面。'),
        h('div', { className: 'uts-diag-summary' },
          h('span', {
            className: 'uts-diag-overall',
            'data-uts-diag-overall': 'true',
            'data-uts-overall': overall.status,
            'data-uts-overall-reason': overall.reason || '',
            // 证据不删只收：本次 run / 就绪快照 / 副作用 / 实际调用 从可见文本挪到胶囊的悬停提示与
            // 机器可读属性上，界面保持干净但读得到同样的值。
            'data-uts-run-mode': run.mode || '',
            'data-uts-diag-updated-clock': updatedIso ? diagClock(updatedIso) : '',
            'data-uts-diag-side-effects': (run.sideEffects || []).map((effect) => effect.kind).join(','),
            'data-uts-diag-actual-calls': (run.actualCalls || []).map((call) => call.tool).join(','),
            title: [
              '状态：' + overallText,
              run.phase === 'running'
                ? '正在读取宿主事件流'
                : (run.mode ? '本轮：' + run.mode + (runTimeIso ? ' · ' + diagClock(runTimeIso) : '') : '尚无诊断记录'),
              updatedIso ? '就绪快照 ' + diagClock(updatedIso) : '',
              (run.sideEffects || []).length ? '副作用 ' + (run.sideEffects || []).map((effect) => effect.kind).join(' · ') : '',
              (run.actualCalls || []).length ? '实际调用 ' + (run.actualCalls || []).map((call) => call.tool).join(' · ') : '',
            ].filter(Boolean).join('；'),
            role: 'status',
          },
            h('i', { className: 'uts-diag-overall-dot', 'aria-hidden': true }),
            h('span', { 'data-uts-overall-text': 'true' }, overallText)),
          run.error
            ? h('p', { className: 'uts-diag-stale', 'data-uts-diag-error': 'true' }, run.error)
            : null,
          stateError
            ? h('p', { className: 'uts-diag-stale', 'data-uts-diag-error': 'true' },
              '就绪快照读取失败（不影响本轮结果）：' + stateError)
            : null,
          h('div', { className: 'uts-diag-action', 'data-uts-diag-action': 'start' },
            h('button', {
              type: 'button', className: 'uts-link-btn',
              'data-uts-diag-start': 'true', 'data-uts-diag-run': 'start',
              'data-uts-action-disabled': runBusy || !canStart ? 'true' : 'false',
              'data-uts-diag-action-note': runBusy ? 'busy' : hasConnection ? 'warm' : 'cold',
              title: runBusy ? '本次诊断正在进行中。'
                : !canStart ? '请先启用运行环境。'
                  : isBlender ? '启动临时 Blender 实例，检查后自动关闭。'
                    : hasConnection ? '重新检查当前连接，不会重启浏览器。'
                    : '启动所选浏览器并创建受管调试页。',
              disabled: runBusy || !canStart,
              onClick: () => startRun('start'),
            }, '开始诊断'))),

        /* ① 实时调试拓扑：五节点 + 四条边（横排），全部取本次 run 的 stage 结果 */
        h('section', { className: 'uts-diag-panel', 'data-uts-diag-section': 'topology' },
          h('div', { className: 'uts-diag-panel-head' },
            h('h3', { className: 'uts-diag-panel-title' }, '调试流程')),
          h('div', { className: 'uts-diag-chain-scroll', tabIndex: 0, 'aria-label': '五步调试流程' },
            h('div', {
              className: 'uts-diag-chain',
              'data-uts-topology': 'true',
              'data-uts-topology-state': overall.status,
              'data-uts-run-phase': run.phase || 'idle',
            }, (() => {
              const cells = [h('div', {
                key: 'rail',
                className: 'uts-diag-rail',
                'data-uts-diag-rail': 'true',
                'aria-hidden': true,
              }, h('i', { className: 'uts-diag-rail-dot', 'data-uts-diag-rail-dot': 'true' }))];
              model.nodes.forEach((node, index) => {
                const stage = node.stage || null;
                const phase = (run.stagePhase || {})[String(node.index)] || 'idle';
                // 没有 run 结果时说「待诊断 / 诊断未完成」，有结果才用五态 + 原因码（中文在前、
                // 英文码在括号里，agent 仍可从 data-uts-stage-reason 读到原码）。
                const nodeStatusText = phase === 'running'
                  ? '检查中…'
                  : (runless || (diagStateLabel(node.state) + (stage && stage.reason ? ' · ' + diagReasonLabel(stage.reason) : '')));
                cells.push(h('div', {
                  key: 'node-' + node.index,
                  className: 'uts-diag-node',
                  'data-uts-node': String(node.index),
                  'data-uts-node-id': node.id,
                  'data-uts-node-state': node.state,
                  'data-uts-node-note': node.sub,
                  'data-uts-stage': String(node.index),
                  'data-uts-stage-status': node.state,
                  'data-uts-stage-phase': phase,
                  'data-uts-stage-reason': (stage && stage.reason) || '',
                  'data-uts-stage-blocked-by': stage && stage.blockedBy !== null && stage.blockedBy !== undefined ? String(stage.blockedBy) : '',
                  'data-uts-stage-duration': stage && stage.durationMs !== null && stage.durationMs !== undefined ? String(stage.durationMs) : '',
                  // 卡片里 name / 职责 / 状态都可能被截断：悬停给出完整四行，不留信息黑洞。
                  title: diagNodeTitle(node, nodeStatusText, stage, phase),
                },
                  h('div', { className: 'uts-diag-node-top' },
                    h('span', { className: 'uts-diag-node-index' }, '步骤 ' + node.index),
                    h('span', { className: 'uts-diag-node-glyph', 'aria-hidden': true }, diagNodeIcon(node.id))),
                  h('div', { className: 'uts-diag-node-role' }, node.role),
                  h('div', { className: 'uts-diag-node-name', 'data-uts-node-name': node.name, title: node.name }, node.name),
                  h('div', { className: 'uts-diag-node-sub', 'data-uts-node-sub': node.sub, title: node.sub }, node.sub),
                  h('div', { className: 'uts-diag-node-status' },
                    h('i', { className: 'uts-diag-dot', 'aria-hidden': true }),
                    h('span', { 'data-uts-node-status': node.state }, nodeStatusText))));
                const edge = model.edges[index];
                if (edge) {
                  cells.push(h('div', {
                    key: 'edge-' + edge.index,
                    className: 'uts-diag-edge',
                    'data-uts-edge': String(edge.index),
                    'data-uts-edge-state': edge.state,
                    'data-uts-edge-label': edge.label,
                    'data-uts-edge-live': edge.live ? 'true' : 'false',
                  },
                    h('span', { className: 'uts-diag-edge-line', 'aria-hidden': true },
                      h('i', { className: 'uts-diag-edge-dot', 'data-uts-edge-dot': 'true' })),
                    edge.state === 'FAIL'
                      ? h('span', { className: 'uts-diag-edge-break', 'aria-hidden': true }, '×')
                      : null,
                    h('span', { className: 'uts-diag-edge-label' }, edge.label)));
                }
              });
              return cells;
            })())),
          h('p', { className: 'uts-diag-flow' },
            '动画只跟随宿主事件回填：这一段开始检查时对应步骤脉冲，检查结束后该段静止；'
            + '只有本轮结论为「正常」的段才继续走球；结论是「异常」的，小球停在那个步骤上并写明原因。')),

        /* ② 六轴：来自 run-end.axes（原词表），没有 run 时才回退 readiness */
        h('section', { className: 'uts-diag-panel', 'data-uts-diag-section': 'axes' },
          h('div', { className: 'uts-diag-panel-head' },
            h('h3', { className: 'uts-diag-panel-title' }, '各模块诊断状态')),
          h('div', { className: 'uts-diag-axes', 'data-uts-axes': target.id || '' },
            axesSource.map((axis, order) => h('div', {
              key: axis.axis,
              className: 'uts-diag-axis',
              'data-uts-axis': axis.axis,
              'data-uts-status': axis.status,
              'data-uts-axis-order': String(order),
              'data-uts-axis-provider': target.id || '',
              'data-uts-axis-source': axis.source || 'readiness',
              'data-uts-axis-run-id': axis.runId || '',
              'data-uts-axis-target': axis.targetId || '',
              'data-uts-axis-checked-at': axis.checkedAt ? String(axis.checkedAt) : '',
              title: axisDetail(axis),
            },
              h('span', { className: 'uts-diag-axis-icon', 'aria-hidden': true }, diagAxisIcon(axis.axis)),
              h('div', { className: 'uts-diag-axis-body' },
                h('div', { className: 'uts-diag-axis-head' },
                  h('span', { className: 'uts-diag-axis-name' }, AXIS_LABEL[axis.axis] || axis.axis),
                  h('span', { className: 'uts-diag-axis-value' }, axisText(axis.axis, axis.status))),
                h('code', {
                  className: 'uts-diag-axis-reason',
                  'data-uts-axis-reason': axis.axis,
                  // 英文码单独留一个属性：界面上是「中文（code）」，agent 读这个属性拿纯码。
                  'data-uts-axis-reason-code': axis.reason || '',
                }, diagReasonLabel(axis.reason) || '无附加原因'),
                (() => {
                    // 六条探测逐行列出；完整列表（含英文 id）在悬停提示里。
                    // 没有检查项的卡片也渲染这块（空内容），保证六张卡片都按三行占位。
                    const rawChecks = axis.checks && typeof axis.checks === 'object' ? axis.checks : {};
                    const rows = Object.entries(rawChecks)
                      .map(([name, check]) => ({ name, status: String(check && check.status ? check.status : check) }));
                    // 界面上的检查项名与状态都写中文（只读求值：跳过），英文 id 留给属性与悬停提示。
                    const zh = rows.map((row) => diagTermLabel(row.name) + '：' + diagTermLabel(row.status));
                    // 一行一项、最多三行；还有几条用 `+n` 写在第三行末尾（完整列表见悬停提示）。
                    const shown = zh.slice(0, DIAG_CHECK_LINES);
                    const hidden = zh.length - shown.length;
                    const truncated = hidden > 0;
                    const pieces = shown.map((textValue, index) => {
                      const last = index === shown.length - 1;
                      if (!(truncated && last)) {
                        return h('span', { key: 'item-' + index, className: 'uts-diag-axis-checks-item' }, textValue);
                      }
                      // 「+n」单独一个 span：更小字号 + 更淡的颜色，读起来是计数标签，不是又一条描述。
                      return h('span', { key: 'item-' + index, className: 'uts-diag-axis-checks-item' },
                        textValue,
                        h('span', {
                          className: 'uts-diag-axis-checks-more',
                          'data-uts-axis-checks-more': String(hidden),
                        }, '+' + hidden));
                    });
                    return h('code', {
                      className: 'uts-diag-axis-checks',
                      'data-uts-axis-checks': axis.axis,
                      'data-uts-axis-checks-total': String(rows.length),
                      // agent 读纯英文对：readonly-eval: skip · target-list: skip · …
                      'data-uts-axis-checks-en': rows.map((row) => row.name + ': ' + row.status).join(' · '),
                      // 被省略的条数：界面上写成「+n」，外部断言可读这个值
                      'data-uts-axis-checks-truncated': truncated ? String(hidden) : '',
                      title: rows.map((row) => diagTermLabel(row.name) + '（' + row.name + '）：' + diagTermLabel(row.status)).join(' · '),
                    }, pieces);
                })()))))),

        /* ③ 诊断日志 + ④ 调试节点职责 */
        h('div', { className: 'uts-diag-bottom' },
          h('section', { className: 'uts-diag-panel', 'data-uts-diag-section': 'events' },
            h('div', { className: 'uts-diag-panel-head' },
              h('h3', { className: 'uts-diag-panel-title' }, '诊断日志')),
            h('div', {
              className: 'uts-diag-events',
              'data-uts-events': 'true',
              'data-uts-event-count': String((run.events || []).length),
            },
              rows.length
                ? rows.map((row) => {
                  // Host 的时间戳是 Date.now() 的数字，先统一转 ISO，否则 `diagClock` 解析失败 →
                  // 每行都显示 `--:--:--`。DOM 属性也写 ISO，方便外部核对。
                  const atIso = diagIsoAt(row.at);
                  const observedIso = diagIsoAt(run.finishedAt);
                  // run-start 不是检查结果，别拿「未知」冒充状态：文案「开始」+ INFO 中性灰点。
                  const statusKey = row.kind === 'run-start' ? 'INFO' : row.status;
                  const statusText = row.kind === 'run-start' ? '开始' : diagStateLabel(row.status);
                  return h('div', {
                    key: 'event-' + (row.seq || 0),
                    className: 'uts-diag-event',
                    'data-uts-event': 'true',
                    'data-uts-event-kind': row.kind,
                    'data-uts-event-axis': row.operation,
                    'data-uts-event-time': atIso,
                    'data-uts-event-time-source': 'host',
                    'data-uts-event-host-checked-at': atIso,
                    'data-uts-event-observed-at': observedIso,
                    'data-uts-event-from': '',
                    'data-uts-event-to': statusKey,
                    'data-uts-event-status': statusKey,
                    'data-uts-event-run-id': row.runId || '',
                    'data-uts-event-seq': String(row.seq || ''),
                    'data-uts-event-operation': row.operation,
                    'data-uts-event-evidence-ref': row.evidenceRef || '',
                    // 英文码单独留属性（agent 读纯码），可见文本走中英对照。
                    'data-uts-event-reason': row.reason || '',
                    title: diagOperationLabel(row.operation) + ' · ' + statusText + (row.reason ? ' · ' + diagReasonLabel(row.reason) : ''),
                  },
                    // SKIPPED 阶段从未执行，Host 就没有 finishedAt：显示「—」而不是假时间或占位符。
                    h('time', { className: 'uts-diag-event-time' }, atIso ? diagClock(atIso) : '—'),
                    h('i', { className: 'uts-diag-event-pin', 'data-uts-event-status': statusKey, 'aria-hidden': true }),
                    h('div', { className: 'uts-diag-event-text' },
                      diagOperationLabel(row.operation) + ' · ' + statusText
                      + (row.reason ? ' · ' + diagReasonLabel(row.reason) : '')
                      // 上游阻塞：写中文，英文键 blockedBy 只留在属性与 NDJSON 里。
                      + (row.blockedBy ? ' · 阻塞于第 ' + row.blockedBy + ' 段' : '')
                      + ' · ' + (row.durationMs === null || row.durationMs === undefined ? '—' : Math.round(row.durationMs * 10) / 10 + 'ms')));
                })
                : h('p', { className: 'uts-diag-empty', 'data-uts-events-empty': 'true' }, '尚未取得宿主诊断结果'))),
          h('section', { className: 'uts-diag-panel', 'data-uts-diag-section': 'duties' },
            h('div', { className: 'uts-diag-panel-head' },
              h('h3', { className: 'uts-diag-panel-title' }, '步骤职责')),
            h('div', { className: 'uts-diag-duties', 'data-uts-duties': 'true' },
              model.duties.map((duty) => h('div', {
                key: 'duty-' + duty.node,
                className: 'uts-diag-duty',
                'data-uts-duty': 'true',
                'data-uts-duty-node': duty.node,
              },
                h('span', { className: 'uts-diag-duty-arrow', 'aria-hidden': true }, '↗'),
                h('span', { className: 'uts-diag-duty-text' },
                  h('strong', null, duty.name),
                  ' ' + duty.text)))))));
    }

    /**
     * 诊断弹层（DSH 的 frame-wide `shell.overlay` 插槽）。
     *
     * 设置弹层太窄，横排五节点链路放不下；这里用一个独立的全宽覆盖层。插槽层本身是
     * click-through，所以条目自己开 `pointer-events`。关闭方式：✕ 按钮、Esc、点遮罩；
     * 关闭即中止进行中的 run（内容组件卸载时 abort）。
     */
    function DiagnosticsOverlay() {
      const overlay = useDiagnosticsOverlay();
      const open = overlay.open === true;
      const closeRef = React.useRef(null);
      React.useEffect(() => {
        if (!open) return undefined;
        const trigger = overlay.trigger;
        const previousOverflow = document.body.style.overflow;
        document.body.style.overflow = 'hidden';
        const onKeyDown = (event) => {
          if (event.key === 'Escape' || event.key === 'Esc') {
            event.stopPropagation();
            event.preventDefault();
            closeDiagnostics();
          }
        };
        document.addEventListener('keydown', onKeyDown, true);
        const focusTimer = setTimeout(() => {
          if (closeRef.current && typeof closeRef.current.focus === 'function') closeRef.current.focus();
        }, 0);
        return () => {
          document.removeEventListener('keydown', onKeyDown, true);
          document.body.style.overflow = previousOverflow;
          clearTimeout(focusTimer);
          if (trigger && trigger.isConnected && typeof trigger.focus === 'function') trigger.focus();
        };
      }, [open, overlay.trigger]);
      if (!open) return null;
      const group = TARGET_ENV_GROUPS.find((item) => item.id === overlay.groupId)
        || { id: overlay.groupId, title: overlay.groupId, targets: [] };
      const titleText = group.title + '诊断';
      const tree = h('div', {
        className: 'uts-diag-modal-overlay',
        'data-uts-diag-modal-overlay': 'true',
        onClick: (event) => {
          if (event.target === event.currentTarget) closeDiagnostics();
        },
      },
        h('div', {
          className: 'uts-diag-modal-panel',
          'data-uts-diag-modal': group.id,
          role: 'dialog',
          'aria-modal': 'true',
          'aria-label': titleText,
          onClick: (event) => event.stopPropagation(),
        },
          h('header', { className: 'uts-diag-modal-head' },
            h('h2', { className: 'uts-page-title' }, titleText),
            h('button', {
              type: 'button',
              className: 'uts-link-btn uts-diag-modal-close',
              'data-uts-diagnostics-back': 'true',
              ref: closeRef,
              onClick: () => closeDiagnostics(),
            }, '关闭')),
          h('div', { className: 'uts-diag-modal-body' },
            h(TargetEnvDiagnostics, { key: group.id, group }))));
      // `shell.overlay` items can end up inside a stacking context that sits below the settings
      // modal; portalling to <body> is the only placement that is reliably on top.
      if (reactDom && typeof reactDom.createPortal === 'function' && typeof document !== 'undefined') {
        return reactDom.createPortal(tree, document.body);
      }
      return tree;
    }

    /**
     * 设置页正文（DSH 设置弹层的独立分区）。标题/描述在这里渲染，因为 settings.section
     * 只提供导航标签，不提供页面标题；下面才是「目标环境配置」分组。
     * 配置真值来自 Host：读取失败显示 `[data-uts-config-error]`，启用开关按 revision 提交。
     */
    function TargetEnvSettingsPage() {
      const hostConfig = useHostConfig(null, 'global');
      const state = hostConfig.state;
      const [hideUnimplemented, setHideUnimplemented] = React.useState(false);
      const [expanded, setExpanded] = React.useState(readExpandedGroups);
      const [submittingEnv, setSubmittingEnv] = React.useState('');
      const [submittingProvider, setSubmittingProvider] = React.useState('');
      const [notice, setNotice] = React.useState(null);
      const aliveRef = React.useRef(true);
      React.useEffect(() => () => { aliveRef.current = false; }, []);
      const configReady = state.revision !== null && !state.error;
      const groups = hideUnimplemented
        ? TARGET_ENV_GROUPS.map((group) => ({ ...group, targets: group.targets.filter((target) => target.state === 'supported') }))
          .filter((group) => group.targets.length > 0)
        : TARGET_ENV_GROUPS;
      function toggleGroup(id) {
        setExpanded((current) => {
          const next = Object.assign({}, current);
          if (next[id]) delete next[id];
          else next[id] = true;
          writeExpandedGroups(next);
          return next;
        });
      }
      function toggleEnvironment(group, next) {
        if (!configReady || submittingEnv) return;
        setSubmittingEnv(group.id);
        setNotice(null);
        putHostConfig({ environments: { [group.id]: { enabled: next } } }, state.revision).then((payload) => {
          if (!aliveRef.current) return;
          const merged = hostConfig.adopt(payload);
          if (payload.config === undefined) hostConfig.reload();
          publishHostConfigChange();
          setSubmittingEnv('');
          setNotice(merged.error
            ? { kind: 'error', text: configErrorText(merged.error) }
            : { kind: 'ok', text: (next ? '已启用 ' : '已禁用 ') + group.title + ' · revision ' + merged.revision });
        }).catch((error) => {
          if (!aliveRef.current) return;
          setSubmittingEnv('');
          if (error && error.code === 'CONFIG_CONFLICT') {
            adoptHostConflict(hostConfig, error);
            setNotice({
              kind: 'conflict',
              text: '配置已被其他窗口修改（CONFIG_CONFLICT）；已按最新 revision 重新读取，本次切换未保存',
            });
            return;
          }
          setNotice({
            kind: 'error',
            text: '保存失败，已回滚为宿主当前值：' + (configErrorText(error && error.message) || '未知错误'),
          });
        });
      }
      /**
       * 运行环境分开关：只写 `environments.<env>.providers.<id>.enabled`，与总开关互不影响。
       * 关闭总开关时不会调用这里，因此各 provider 的已保存值保持不变。
       */
      function toggleProvider(group, providerId, next) {
        if (!configReady || submittingEnv || submittingProvider) return;
        setSubmittingProvider(providerId);
        setNotice(null);
        const patch = { environments: { [group.id]: { providers: { [providerId]: { enabled: next } } } } };
        putHostConfig(patch, state.revision).then((payload) => {
          if (!aliveRef.current) return;
          const merged = hostConfig.adopt(payload);
          if (payload.config === undefined) hostConfig.reload();
          publishHostConfigChange();
          setSubmittingProvider('');
          const target = (group.targets || []).find((item) => item.id === providerId);
          const name = target && target.name ? target.name : providerId;
          setNotice(merged.error
            ? { kind: 'error', text: configErrorText(merged.error) }
            : { kind: 'ok', text: (next ? '已启用运行环境 ' : '已禁用运行环境 ') + name + ' · revision ' + merged.revision });
        }).catch((error) => {
          if (!aliveRef.current) return;
          setSubmittingProvider('');
          if (error && error.code === 'CONFIG_CONFLICT') {
            adoptHostConflict(hostConfig, error);
            setNotice({
              kind: 'conflict',
              text: '配置已被其他窗口修改（CONFIG_CONFLICT）；已按最新 revision 重新读取，本次切换未保存',
            });
            return;
          }
          setNotice({
            kind: 'error',
            text: '保存失败，已回滚为宿主当前值：' + (configErrorText(error && error.message) || '未知错误'),
          });
        });
      }
      const errorText = notice && notice.kind !== 'ok' ? notice.text : state.error;
      return h('section', {
        className: 'uts-settings',
        'data-uts-settings': 'page',
        'data-uts-hide-unimplemented': String(hideUnimplemented),
        'data-uts-config-revision': state.revision === null ? '' : String(state.revision),
        'data-uts-config-status': state.error ? 'error' : state.revision === null ? 'loading' : 'ready',
      },
        h('style', null, TARGET_ENV_CSS),
        h('header', { className: 'uts-head' },
          h('div', { className: 'uts-head-row' },
            h('h2', { className: 'uts-page-title' }, 'UI 测试'),
            // 不再提供「重新读取」按钮：面板一打开就会自动读一次 Host 配置
            // （useHostConfig 挂载即 GET /config?view=global），CONFIG_CONFLICT 时也会自动 adopt/reload。
            h('div', { className: 'uts-config-actions' },
              h('div', { className: 'uts-filter' },
                h('span', null, '隐藏未实现'),
                h(TargetEnvSwitch, { label: '隐藏未实现', checked: hideUnimplemented, onChange: setHideUnimplemented })))),
          h('p', { className: 'uts-page-desc' }, '启用 Web 或 3D 视图，并选择用于调试的运行环境。'),
          errorText
            ? h('p', {
                className: 'uts-config-error',
                role: 'alert',
                'data-uts-config-error': notice && notice.kind ? notice.kind : 'read',
              }, errorText)
            : null,
          notice && notice.kind === 'ok'
            ? h('p', { className: 'uts-config-meta', role: 'status', 'data-uts-config-notice': 'ok' }, notice.text)
            : null),
        h('div', { className: 'uts-body' },
          h('div', { className: 'uts-groups' }, groups.length
            ? groups.map((group) => {
                const providers = providersFromConfig(state.config, group.id);
                return h(TargetEnvGroup, {
                  key: group.id,
                  group,
                  expanded: expanded[group.id] === true,
                  onToggle: toggleGroup,
                  envEnabled: enabledFromConfig(state.config, group.id) === true,
                  providers,
                  currentProvider: Object.keys(providers || {}).find(id => providers[id] === true),
                  configReady,
                  configError: state.loading ? '正在读取宿主配置…' : state.error,
                  busy: submittingEnv === group.id || submittingProvider !== '',
                  onToggleEnv: (next) => toggleEnvironment(group, next),
                  onToggleProvider: (providerId, next) => toggleProvider(group, providerId, next),
                });
              })
            : h('p', { className: 'uts-empty' }, '暂无已实现的目标'))));
    }
