    const BLENDER_DEFAULT_PROJECT = '默认场景';
    const BLENDER_FILE_ICONS = {
      folder: 'M3 6h7l2 2h9v11H3z', file: 'M5 3h9l5 5v13H5zM14 3v6h5',
      back: 'm14 6-6 6 6 6M8 12h13', forward: 'm10 6 6 6-6 6M16 12H3', up: 'm6 10 6-6 6 6M12 4v16',
      refresh: 'M20 4v6h-6M4 20v-6h6M5 9a7 7 0 0 1 12-4l3 5M4 14l3 5a7 7 0 0 0 12-4',
      newFolder: 'M3 6h7l2 2h9v12H3zM15 11v6M12 14h6',
      search: 'M15.5 15.5 21 21M18 10a8 8 0 1 1-16 0 8 8 0 0 1 16 0Z',
      list: 'M8 5h13M8 12h13M8 19h13M3 5h1M3 12h1M3 19h1',
      compact: 'M3 4h7v16H3zM14 4h7v16h-7z', grid: 'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
      filter: 'M3 4h18l-7 8v7l-4 2v-9z', settings: 'M4 6h16M4 12h16M4 18h16M8 3v6M16 9v6M10 15v6',
      preview: 'M4 7.5 12 3l8 4.5v9L12 21l-8-4.5zM4 7.5l8 4.5 8-4.5M12 12v9',
    };
    function BlenderFileIcon({ name, size = 16 }) {
      return h('svg', { width: size, height: size, viewBox: '0 0 24 24', 'aria-hidden': true, focusable: false },
        h('path', { d: BLENDER_FILE_ICONS[name], fill: 'none', stroke: 'currentColor', strokeWidth: 1.6, strokeLinecap: 'round', strokeLinejoin: 'round' }));
    }
    const blenderFileLeaf = path => path.split('/').pop();
    const blenderFileParent = path => path.split('/').slice(0, -1).join('/');
    function blenderFileSize(bytes) {
      if (!Number.isFinite(bytes)) return '—';
      if (bytes < 1024) return `${bytes} B`;
      return bytes < 1024 * 1024 ? `${(bytes / 1024).toFixed(1)} KiB` : `${(bytes / (1024 * 1024)).toFixed(1)} MiB`;
    }
    function blenderFileEntries(listing, directory, query, sort, descending, showFolders) {
      if (!listing) return [];
      const directoryInfo = new Map((listing.directoryDetails || []).map(item => [item.name, item]));
      const entries = [
        ...(showFolders ? (listing.directories || []).map(name => ({ ...directoryInfo.get(name), name, kind: 'folder' })) : []),
        ...(listing.projectDetails || listing.projects.map(name => ({ name }))).map(item => ({ ...item, kind: 'file' })),
      ].filter(item => query || blenderFileParent(item.name) === directory);
      const collator = new Intl.Collator(undefined, { numeric: true, sensitivity: 'base' });
      return entries.sort((a, b) => {
        if (a.kind !== b.kind) return a.kind === 'folder' ? -1 : 1;
        const order = sort === 'name' ? collator.compare(blenderFileLeaf(a.name), blenderFileLeaf(b.name))
          : (a[sort] || 0) - (b[sort] || 0);
        return (order || collator.compare(a.name, b.name)) * (descending ? -1 : 1);
      });
    }
    function BlenderProjectPreview({ scope, item, revision }) {
      const [image, setImage] = React.useState(null);
      const [state, setState] = React.useState('empty');
      React.useEffect(() => {
        setImage(null);
        if (item?.kind !== 'file') { setState('empty'); return undefined; }
        const controller = new AbortController();
        let url;
        setState('loading');
        fetch(HOST_BASE + '/blender/project-preview?project=' + encodeURIComponent(item.name), {
          credentials: 'same-origin', headers: scopeHeaders(scope),
          signal: AbortSignal.any([controller.signal, AbortSignal.timeout(10000)]),
        }).then(response => {
          if (!response.ok || !response.headers.get('content-type')?.startsWith('image/png')) throw new Error('preview unavailable');
          return response.blob();
        }).then(blob => {
          if (controller.signal.aborted) return;
          url = URL.createObjectURL(blob);
          setImage(url); setState('ready');
        }).catch(() => { if (!controller.signal.aborted) setState('empty'); });
        return () => { controller.abort(); if (url) URL.revokeObjectURL(url); };
      }, [scope, item?.name, item?.kind, revision]);
      return h('aside', { className: 'utb-file-preview', 'aria-label': '工程预览', 'data-utb-project-preview-state': state },
        h('div', { className: 'utb-file-preview-heading' }, '工程预览'),
        h('div', { className: 'utb-file-preview-surface' }, image && state === 'ready'
          ? h('img', { src: image, alt: `${blenderFileLeaf(item.name)} 预览`, draggable: false, onError: () => { setImage(null); setState('empty'); } })
          : h('div', { className: 'utb-file-empty', role: 'status' },
            h(BlenderFileIcon, { name: 'preview', size: 48 }),
            h('strong', null, state === 'loading' ? '正在加载预览…' : item?.kind === 'file' ? '暂无预览图' : '选择一个 Blender 工程'),
            h('span', null, state === 'loading' ? '' : item?.kind === 'file'
              ? '打开工程后会生成或更新预览。' : '在右侧选择 .blend 文件查看预览。'))),
        item?.kind === 'file' && h('div', { className: 'utb-file-preview-caption', title: item.name },
          h('strong', null, blenderFileLeaf(item.name)), h('span', null, blenderFileSize(item.size))));
    }

    function BlenderProjectThumbnail({ scope, item }) {
      const node = React.useRef(null);
      const [visible, setVisible] = React.useState(false);
      const [url, setUrl] = React.useState('');
      React.useEffect(() => {
        const observer = new IntersectionObserver(entries => {
          if (entries.some(entry => entry.isIntersecting)) { setVisible(true); observer.disconnect(); }
        });
        observer.observe(node.current);
        return () => observer.disconnect();
      }, []);
      React.useEffect(() => {
        if (!visible) return undefined;
        const controller = new AbortController();
        let objectUrl;
        fetch(HOST_BASE + '/blender/project-preview?project=' + encodeURIComponent(item.name), {
          credentials: 'same-origin', headers: scopeHeaders(scope),
          signal: AbortSignal.any([controller.signal, AbortSignal.timeout(10000)]),
        }).then(response => { if (!response.ok) throw new Error('preview unavailable'); return response.blob(); })
          .then(blob => { if (!controller.signal.aborted) { objectUrl = URL.createObjectURL(blob); setUrl(objectUrl); } }).catch(() => {});
        return () => { controller.abort(); if (objectUrl) URL.revokeObjectURL(objectUrl); };
      }, [scope, item.name, item.modifiedAt, visible]);
      return h('span', { ref: node, className: 'utb-file-thumbnail' }, url
        ? h('img', { src: url, alt: '', onError: () => setUrl('') })
        : h(BlenderFileIcon, { name: 'file', size: 42 }));
    }

    function BlenderProjectDialog({ scope, onClose, onLoad }) {
      const [listing, setListing] = React.useState(null);
      const [error, setError] = React.useState('');
      const [loading, setLoading] = React.useState(true);
      const [refresh, setRefresh] = React.useState(0);
      const [navigation, setNavigation] = React.useState({ paths: [''], index: 0 });
      const directory = navigation.paths[navigation.index];
      const [pathDraft, setPathDraft] = React.useState('/');
      const [query, setQuery] = React.useState('');
      const search = query.trim();
      const [selection, setSelection] = React.useState(null);
      const [filename, setFilename] = React.useState('');
      const [view, setView] = React.useState('list');
      const [sort, setSort] = React.useState('name');
      const [descending, setDescending] = React.useState(false);
      const [showFolders, setShowFolders] = React.useState(true);
      const [popover, setPopover] = React.useState('');
      const [newFolder, setNewFolder] = React.useState('');
      const [creating, setCreating] = React.useState(false);
      const dialog = React.useRef(null);
      const fileField = React.useRef(null);
      const mutation = React.useRef(null);
      const titleId = React.useId();
      React.useLayoutEffect(() => {
        const node = dialog.current;
        node.showModal();
        return () => { node.close(); mutation.current?.abort(); };
      }, []);
      React.useEffect(() => {
        const controller = new AbortController();
        setLoading(true); setError('');
        const params = new URLSearchParams({ directory });
        if (search) params.set('q', search);
        const timer = setTimeout(() => {
          getHost('/blender/projects?' + params, scope, controller.signal)
            .then(value => {
              if (controller.signal.aborted) return;
              setListing(value);
              setSelection(current => current && (value.projects.includes(current.name) || value.directories.includes(current.name)) ? current : null);
            })
            .catch(reason => {
              if (controller.signal.aborted) return;
              setListing(null);
              setError(reason.message || (search ? '无法搜索工程。' : '无法读取工作区。'));
            })
            .finally(() => { if (!controller.signal.aborted) setLoading(false); });
        }, search ? 200 : 0);
        return () => { clearTimeout(timer); controller.abort(); };
      }, [scope, directory, refresh, search]);
      function resetFolderState(path) {
        setListing(null); setLoading(true); setPathDraft('/' + path);
        setSelection(null); setFilename(''); setQuery(''); setError(''); setPopover('');
      }
      function navigate(path) {
        if (path === directory) { setPathDraft('/' + path); return; }
        setNavigation(current => ({ paths: [...current.paths.slice(0, current.index + 1), path], index: current.index + 1 }));
        resetFolderState(path);
      }
      function travel(delta) {
        const index = navigation.index + delta;
        if (index < 0 || index >= navigation.paths.length) return;
        setNavigation(current => ({ ...current, index })); resetFolderState(navigation.paths[index]);
      }
      const relativeName = name => directory ? name.slice(directory.length + 1) : name;
      function changeQuery(value) {
        setQuery(value);
        if (value.trim() === search) return;
        setListing(null); setLoading(true); setSelection(null); setFilename(''); setError('');
      }
      function select(item) { setSelection(item); setFilename(item.kind === 'file' ? relativeName(item.name) : ''); }
      function activate(item) { if (item.kind === 'folder') navigate(item.name); else onLoad(item.name); }
      function openSelection(event) {
        event?.preventDefault();
        if (loading || creating) return;
        if (selection?.kind === 'folder' && !filename) { navigate(selection.name); return; }
        const name = filename.trim();
        const path = selection?.kind === 'file' ? selection.name : directory ? `${directory}/${name}` : name;
        if (listing?.projects.includes(path)) onLoad(path);
        else setError('请从列表选择一个 .blend 工程。');
      }
      function changeSort(key) { if (sort === key) setDescending(value => !value); else { setSort(key); setDescending(false); } }
      async function createFolder(event) {
        event.preventDefault();
        if (mutation.current || !newFolder.trim()) return;
        const controller = new AbortController(); mutation.current = controller; setCreating(true); setError('');
        try {
          const response = await fetch(HOST_BASE + '/blender/project-directory', { method: 'POST', credentials: 'same-origin',
            headers: { ...scopeHeaders(scope), 'content-type': 'application/json' },
            body: JSON.stringify({ parent: directory, name: newFolder.trim() }),
            signal: AbortSignal.any([controller.signal, AbortSignal.timeout(10000)]) });
          const result = await response.json();
          if (!response.ok) throw new Error(result.error || '无法创建文件夹。');
          if (!controller.signal.aborted) { setPopover(''); setNewFolder(''); setRefresh(value => value + 1); }
        } catch (reason) { if (!controller.signal.aborted) setError(reason.message || '无法创建文件夹。'); }
        finally { mutation.current = null; if (!controller.signal.aborted) setCreating(false); }
      }
      const entries = blenderFileEntries(listing, directory, search, sort, descending, showFolders);
      const selectedItem = selection && entries.find(item => item.name === selection.name);
      const toolbarButton = (name, label, onClick, disabled = false, extra = {}) => h('button', {
        type: 'button', className: 'utb-file-icon-button', title: label, 'aria-label': label, disabled, onClick, ...extra,
      }, h(BlenderFileIcon, { name }));
      const dateLabel = timestamp => timestamp ? new Intl.DateTimeFormat(undefined, { dateStyle: 'short', timeStyle: 'short' }).format(new Date(timestamp)) : '—';
      return h('dialog', { ref: dialog, className: 'utb-file-dialog', 'aria-labelledby': titleId,
        'data-utb-blender-file-dialog': '', onCancel: event => { event.preventDefault(); onClose(); },
        onClick: event => { if (event.target === dialog.current) { const rect = dialog.current.getBoundingClientRect(); if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) onClose(); } },
        onKeyDown: event => { event.stopPropagation(); if (event.key === 'Escape' && popover) { event.preventDefault(); setPopover(''); } } },
        h('h2', { id: titleId, className: 'utb-file-title' }, '打开 Blender 工程', h('span', null, listing?.rootLabel || '当前 DSH 工作区'),
          h('button', { type: 'button', 'aria-label': '关闭工程选择器', onClick: onClose }, '×')),
        h('div', { className: 'utb-file-toolbar' },
          h('div', { className: 'utb-file-nav' }, toolbarButton('back', '后退', () => travel(-1), navigation.index === 0),
            toolbarButton('forward', '前进', () => travel(1), navigation.index === navigation.paths.length - 1),
            toolbarButton('up', '上一级', () => navigate(blenderFileParent(directory)), directory === ''),
            toolbarButton('refresh', '刷新文件列表', () => setRefresh(value => value + 1), loading)),
          toolbarButton('newFolder', '新建文件夹', () => { setPopover(value => value === 'newFolder' ? '' : 'newFolder'); setNewFolder(''); }, loading,
            { 'aria-expanded': popover === 'newFolder' }),
          h('form', { className: 'utb-file-location', onSubmit: event => { event.preventDefault(); const path = pathDraft.trim().replaceAll('\\', '/').replace(/^\/+|\/+$/gu, ''); navigate(path); } },
            h('label', { className: 'utb-file-root', title: '当前 DSH 工作区' }, '工作区'),
            h('input', { 'aria-label': '工作区内路径', value: pathDraft, spellCheck: false, autoComplete: 'off', onChange: event => setPathDraft(event.target.value) })),
          h('label', { className: 'utb-file-search' }, h(BlenderFileIcon, { name: 'search' }),
            h('input', { type: 'search', 'aria-label': '搜索文件', placeholder: '搜索', value: query, onChange: event => changeQuery(event.target.value) })),
          h('div', { className: 'utb-file-views', role: 'group', 'aria-label': '显示方式' },
            ['list', 'compact', 'grid'].map(mode => toolbarButton(mode, { list: '详细列表', compact: '紧凑列表', grid: '缩略图' }[mode], () => setView(mode), false, { key: mode, 'aria-pressed': view === mode }))),
          toolbarButton('filter', '文件筛选', () => setPopover(value => value === 'filter' ? '' : 'filter'), false, { 'aria-expanded': popover === 'filter', 'aria-pressed': true }),
          toolbarButton('settings', '显示设置', () => setPopover(value => value === 'settings' ? '' : 'settings'), false, { 'aria-expanded': popover === 'settings' })),
        popover && h('div', { className: 'utb-file-options', 'data-utb-file-options': popover },
          popover === 'newFolder' ? h('form', { onSubmit: createFolder }, h('label', null, '新文件夹名称',
            h('input', { autoFocus: true, value: newFolder, maxLength: 128, onChange: event => setNewFolder(event.target.value), 'aria-label': '新文件夹名称' })),
            h('button', { type: 'submit', disabled: creating || !newFolder.trim() }, creating ? '创建中…' : '创建'),
            h('button', { type: 'button', onClick: () => setPopover('') }, '取消'))
            : popover === 'filter' ? h(React.Fragment, null,
              h('span', null, '文件类型：Blender 工程（*.blend）'),
              h('label', null, h('input', { type: 'checkbox', checked: showFolders, onChange: event => setShowFolders(event.target.checked) }), '显示文件夹'))
              : h(React.Fragment, null, h('label', null, '排序依据', h('select', { value: sort, onChange: event => setSort(event.target.value) },
                h('option', { value: 'name' }, '名称'), h('option', { value: 'modifiedAt' }, '修改日期'), h('option', { value: 'size' }, '尺寸'))),
                h('label', null, h('input', { type: 'checkbox', checked: descending, onChange: event => setDescending(event.target.checked) }), '降序排列'))),
        h('div', { className: 'utb-file-body' },
          h(BlenderProjectPreview, { key: `${directory}:${selectedItem?.name || ''}`, scope, item: selectedItem, revision: refresh }),
          h('section', { className: 'utb-file-browser', 'aria-label': '工作区文件' },
            h('div', { className: 'utb-file-columns', hidden: view !== 'list' },
              [['name', '名称'], ['modifiedAt', '修改日期'], ['size', '尺寸']].map(([key, label]) => h('button', {
                key, type: 'button', onClick: () => changeSort(key), 'aria-label': `按${label}排序`,
              }, label, sort === key ? descending ? ' ▾' : ' ▴' : ''))),
            h('div', { className: `utb-file-list is-${view}`, 'aria-busy': loading, 'data-utb-file-directory': directory },
              !loading && entries.map(item => h('button', { key: item.name, type: 'button',
                className: `utb-file-entry${selection?.name === item.name ? ' is-selected' : ''}${item.kind === 'folder' ? ' is-folder' : ''}`,
                'aria-pressed': selection?.name === item.name, 'data-utb-blender-project-option': item.kind === 'file' ? item.name : undefined,
                'data-utb-blender-directory': item.kind === 'folder' ? item.name : undefined, title: item.name,
                onClick: () => select(item), onDoubleClick: () => activate(item),
                onKeyDown: event => {
                  if (event.key === 'Enter') { event.preventDefault(); activate(item); }
                  else if (['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) {
                    event.preventDefault();
                    const index = entries.findIndex(entry => entry.name === item.name);
                    const next = event.key === 'Home' ? 0 : event.key === 'End' ? entries.length - 1
                      : Math.max(0, Math.min(entries.length - 1, index + (event.key === 'ArrowDown' ? 1 : -1)));
                    select(entries[next]);
                    event.currentTarget.parentElement.children[next]?.focus();
                  }
                } },
                h('span', { className: 'utb-file-entry-name' }, view === 'grid' && item.kind === 'file'
                  ? h(BlenderProjectThumbnail, { scope, item })
                  : h(BlenderFileIcon, { name: item.kind === 'folder' ? 'folder' : 'file', size: view === 'grid' ? 42 : 16 }),
                  h('span', null, relativeName(item.name))),
                h('span', { className: 'utb-file-entry-date' }, dateLabel(item.modifiedAt)),
                h('span', { className: 'utb-file-entry-size' }, item.kind === 'folder' ? '' : blenderFileSize(item.size)))),
              loading && !search && h('div', { className: 'utb-file-list-message', role: 'status' }, '正在读取文件夹…'),
              !loading && !error && !entries.length && h('div', { className: 'utb-file-list-message', role: 'status' }, search ? '没有匹配的文件' : '此文件夹中没有 .blend 工程')),
            loading && search && h('div', { className: 'utb-file-search-status', role: 'status' },
              h('span', { className: 'utb-file-search-spinner', 'aria-hidden': true }), '正在搜索子文件夹…'))),
        error && h('div', { className: 'utb-file-error', role: 'alert' }, error),
        h('form', { className: 'utb-file-footer', onSubmit: openSelection },
          h('input', { ref: fileField, 'aria-label': '文件名', placeholder: '文件名', autoComplete: 'off', spellCheck: false, value: filename,
            onChange: event => { setFilename(event.target.value); setSelection(null); setError(''); } }),
          h('button', { type: 'submit', className: 'utb-file-open', disabled: loading || creating || (!filename.trim() && !selection) }, '打开'),
          h('button', { type: 'button', onClick: onClose }, '取消')));
    }

    function BlenderProjectBar({ scope, project, disabled, onLoad }) {
      const [open, setOpen] = React.useState(false);
      const trigger = React.useRef(null);
      React.useEffect(() => { if (disabled) setOpen(false); }, [disabled]);
      function close() { setOpen(false); trigger.current?.focus({ preventScroll: true }); }
      function load(name) { close(); onLoad(name); }
      const picker = open && h(BlenderProjectDialog, { scope, onClose: close, onLoad: load });
      return h(React.Fragment, null,
        h('div', { className: 'utb-blender-project' },
          h('div', { className: 'utb-addr-wrap' },
            h('input', { className: 'utb-addr', 'aria-label': '当前 Blender 工程',
              value: project || BLENDER_DEFAULT_PROJECT, title: project || BLENDER_DEFAULT_PROJECT, readOnly: true }),
            h('button', { ref: trigger, type: 'button', className: 'utb-addr-hist utb-blender-project-picker', disabled,
              'aria-label': '选择 Blender 工程', 'aria-haspopup': 'dialog', 'aria-expanded': open,
              title: '选择 Blender 工程', 'data-utb-blender-project-picker': '', onClick: () => setOpen(true) },
              h(IconChevron, null))),
          h('button', { type: 'button', className: 'utb-btn', disabled, title: '重载 Blender', 'aria-label': '重载 Blender',
            onClick: () => onLoad(project) }, h(IconReload, null)),
          h('button', { type: 'button', className: 'utb-btn', disabled: disabled || !project, title: '返回默认场景', 'aria-label': '返回默认场景',
            onClick: () => load(null) }, h(BlenderFileIcon, { name: 'preview' }))),
        picker && (reactDom?.createPortal ? reactDom.createPortal(picker, document.body) : picker));
    }
