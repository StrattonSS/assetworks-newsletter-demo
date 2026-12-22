(function () {
  'use strict';

  var DATA_URL = 'data/drafts.json';
  var STATUS_URL = 'data/status.json';
  var DECISIONS_KEY = 'aw-editorial-decisions-v1';
  var IMPORTS_KEY = 'aw-editorial-imports-v1';

  var STATUS_LABELS = {
    pending: 'Pending review',
    approved: 'Approved',
    rejected: 'Revisions requested',
    scheduled: 'Scheduled',
    ready_for_delivery: 'Ready for delivery'
  };

  var remoteDrafts = [];
  var remoteStatus = null;
  var decisions = load(DECISIONS_KEY, {});
  var imports = load(IMPORTS_KEY, []);
  var selectedId = null;

  var queueEl = document.getElementById('queue');
  var statusBarEl = document.getElementById('status-bar');
  var draftPanelEl = document.getElementById('draft-panel');
  var approvalPanelEl = document.getElementById('approval-panel');
  var importFormEl = document.getElementById('import-form');
  var importJsonEl = document.getElementById('import-json');
  var importErrorEl = document.getElementById('import-error');
  var resetBtnEl = document.getElementById('reset-btn');

  function load(key, fallback) {
    try {
      var value = JSON.parse(localStorage.getItem(key));
      return value === null || value === undefined ? fallback : value;
    } catch (err) {
      return fallback;
    }
  }

  function save(key, value) {
    try {
      localStorage.setItem(key, JSON.stringify(value));
    } catch (err) {
      /* Storage may be unavailable in private mode. The demo still works in memory. */
    }
  }

  function el(tag, attrs) {
    var node = document.createElement(tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (key) {
        var value = attrs[key];
        if (value === null || value === undefined || value === false) return;
        if (key === 'class') node.className = value;
        else if (key.indexOf('on') === 0) node.addEventListener(key.slice(2), value);
        else node.setAttribute(key, value === true ? '' : value);
      });
    }
    for (var i = 2; i < arguments.length; i++) {
      addChild(node, arguments[i]);
    }
    return node;
  }

  function addChild(node, child) {
    if (child === null || child === undefined) return;
    if (Array.isArray(child)) {
      child.forEach(function (item) { addChild(node, item); });
      return;
    }
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }

  function isValidBlogUrl(value) {
    if (typeof value !== 'string') return false;
    var u;
    try {
      u = new URL(value);
    } catch (err) {
      return false;
    }
    return u.protocol === 'https:' &&
      u.hostname === 'www.goassetworks.com' &&
      (u.pathname === '/blog' || u.pathname.indexOf('/blog/') === 0);
  }

  function formatDate(iso) {
    var date = new Date(iso);
    if (isNaN(date.getTime())) return String(iso);
    return date.toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' });
  }

  function allDrafts() {
    var merged = imports.concat(remoteDrafts)
      .filter(function (d) {
        return d && typeof d === 'object' && typeof d.id === 'string';
      })
      .map(function (d) {
        var decision = decisions[d.id] || {};
        return {
          id: d.id,
          created_at: d.created_at || '',
          mode: d.mode || '',
          subject: typeof d.subject === 'string' ? d.subject : '',
          preheader: typeof d.preheader === 'string' ? d.preheader : '',
          intro: typeof d.intro === 'string' ? d.intro : '',
          stories: Array.isArray(d.stories) ? d.stories : [],
          status: decision.status || d.status || 'pending',
          notes: typeof decision.notes === 'string' ? decision.notes : (d.notes || ''),
          scheduled: decision.scheduled !== undefined ? decision.scheduled : (d.scheduled || null)
        };
      });
    merged.sort(function (a, b) {
      return String(b.created_at).localeCompare(String(a.created_at));
    });
    return merged;
  }

  function setDecision(id, patch) {
    decisions[id] = Object.assign({}, decisions[id] || {}, patch);
    save(DECISIONS_KEY, decisions);
    render();
  }

  function renderStatus() {
    var s = remoteStatus || {};
    var text;
    var tone = 'idle';
    if (!s.last_run || !s.status || s.status === 'never') {
      text = 'No scheduled agent run yet. The sample draft is shown. The agent runs every 6 hours on GitHub Actions.';
    } else if (s.status === 'success') {
      tone = 'ok';
      text = 'Last agent run: ' + formatDate(s.last_run) + '. A new draft was published.';
    } else if (s.status === 'no_new_posts') {
      text = 'Last agent run: ' + formatDate(s.last_run) + '. No new posts since the last draft.';
    } else if (s.status === 'failed') {
      tone = 'bad';
      text = 'Last agent run: ' + formatDate(s.last_run) + '. The agent run failed. No draft was created.';
    } else {
      text = 'Last agent run: ' + formatDate(s.last_run) + '.';
    }
    statusBarEl.replaceChildren(
      el('span', { class: 'status-dot ' + tone, 'aria-hidden': 'true' }),
      el('span', null, text)
    );
  }

  function renderQueue(drafts) {
    queueEl.replaceChildren();
    if (!drafts.length) {
      queueEl.append(el('p', { class: 'queue-empty' }, 'No drafts yet.'));
      return;
    }
    drafts.forEach(function (d) {
      queueEl.append(el('button', {
        type: 'button',
        class: 'queue-item' + (d.id === selectedId ? ' active' : ''),
        'aria-current': d.id === selectedId ? 'true' : null,
        onclick: function () {
          selectedId = d.id;
          render();
        }
      },
        el('span', { class: 'queue-subject' }, d.subject || 'Untitled draft'),
        el('span', { class: 'badge ' + d.status }, STATUS_LABELS[d.status] || d.status)
      ));
    });
  }

  function renderDraft(d) {
    draftPanelEl.replaceChildren();
    if (!d) {
      draftPanelEl.append(el('div', { class: 'panel' },
        el('p', { class: 'hint' }, 'No drafts yet. Run the agent or import a report below.')
      ));
      return;
    }

    var meta = [];
    if (d.created_at) meta.push('Created ' + formatDate(d.created_at));
    if (d.mode) meta.push(d.mode);

    var card = el('div', { class: 'panel' },
      el('div', { class: 'draft-head' },
        el('h2', null, d.subject || 'Untitled draft'),
        el('span', { class: 'badge ' + d.status }, STATUS_LABELS[d.status] || d.status)
      ),
      meta.length ? el('p', { class: 'meta' }, meta.join(' \u00b7 ')) : null,
      d.intro ? el('p', { class: 'intro' }, d.intro) : null
    );

    d.stories.forEach(function (s) {
      if (!s || typeof s !== 'object') return;
      var story = el('article', { class: 'story' },
        el('h3', null, s.heading || ''),
        el('p', null, s.summary || '')
      );
      if (isValidBlogUrl(s.url)) {
        story.append(el('a', { href: s.url, target: '_blank', rel: 'noopener' }, 'View source \u2197'));
      }
      card.append(story);
    });

    draftPanelEl.append(card);
  }

  function renderApproval(d) {
    approvalPanelEl.replaceChildren();
    if (!d) return;

    var panel = el('div', { class: 'panel' }, el('h2', null, 'Approval & scheduling'));
    var errorEl = el('p', { class: 'error', hidden: true });

    function fail(message) {
      errorEl.textContent = message;
      errorEl.hidden = false;
    }

    if (d.status === 'pending' || d.status === 'rejected') {
      var notes = el('textarea', { id: 'notes', placeholder: 'Optional notes for the editorial team' });
      notes.value = d.notes || '';
      panel.append(
        el('label', { for: 'notes' }, 'Reviewer notes'),
        notes,
        errorEl,
        el('div', { class: 'actions' },
          el('button', {
            type: 'button',
            class: 'btn',
            onclick: function () { setDecision(d.id, { status: 'approved', notes: notes.value }); }
          }, 'Approve'),
          el('button', {
            type: 'button',
            class: 'btn secondary',
            onclick: function () { setDecision(d.id, { status: 'rejected', notes: notes.value }); }
          }, 'Request revisions')
        )
      );
    } else if (d.status === 'approved') {
      var when = el('input', { type: 'datetime-local', id: 'when', required: true });
      panel.append(
        el('label', { for: 'when' }, 'Send date and time (your local time)'),
        when,
        errorEl,
        el('div', { class: 'actions' },
          el('button', {
            type: 'button',
            class: 'btn',
            onclick: function () {
              errorEl.hidden = true;
              if (!when.value) { fail('Choose a date and time.'); return; }
              var date = new Date(when.value);
              if (isNaN(date.getTime())) { fail('Choose a valid date and time.'); return; }
              if (date.getTime() <= Date.now()) { fail('Choose a future time.'); return; }
              setDecision(d.id, { status: 'scheduled', scheduled: date.toISOString() });
            }
          }, 'Schedule')
        )
      );
    } else if (d.status === 'scheduled') {
      panel.append(
        el('p', null, 'Scheduled for ' + formatDate(d.scheduled) + ' (your local time).'),
        el('p', { class: 'meta' }, 'UTC: ' + d.scheduled),
        el('div', { class: 'actions' },
          el('button', {
            type: 'button',
            class: 'btn secondary',
            onclick: function () { setDecision(d.id, { status: 'approved', scheduled: null }); }
          }, 'Cancel schedule')
        )
      );
    } else if (d.status === 'ready_for_delivery') {
      panel.append(el('p', null, 'Scheduled time reached. Ready for delivery. No email was sent.'));
    } else {
      panel.append(el('p', { class: 'hint' }, 'Unknown draft status: ' + d.status));
    }

    approvalPanelEl.append(panel);
  }

  function render() {
    var drafts = allDrafts();
    if (!selectedId || !drafts.some(function (d) { return d.id === selectedId; })) {
      selectedId = drafts.length ? drafts[0].id : null;
    }
    renderStatus();
    renderQueue(drafts);
    var current = drafts.find(function (d) { return d.id === selectedId; }) || null;
    renderDraft(current);
    renderApproval(current);
  }

  function parseReport(raw) {
    var data;
    try {
      data = JSON.parse(raw);
    } catch (err) {
      throw new Error('Invalid JSON');
    }
    var d = data && typeof data === 'object' ? (data.draft !== undefined ? data.draft : data) : null;
    if (!d || typeof d !== 'object' || Array.isArray(d)) throw new Error('Invalid draft');

    if (!Array.isArray(d.stories) || d.stories.length < 1 || d.stories.length > 5) {
      throw new Error('Expected 1-5 stories');
    }
    ['subject', 'intro'].forEach(function (key) {
      if (typeof d[key] !== 'string' || !d[key].trim()) throw new Error('Missing ' + key);
    });

    var cleaned = d.stories.map(function (s) {
      if (!s || typeof s !== 'object' || Array.isArray(s)) throw new Error('Invalid story');
      if (!isValidBlogUrl(s.url)) throw new Error('Only official blog URLs allowed');
      ['heading', 'summary'].forEach(function (key) {
        if (typeof s[key] !== 'string' || !s[key].trim()) throw new Error('Missing story ' + key);
      });
      return {
        heading: String(s.heading).slice(0, 180),
        summary: String(s.summary).slice(0, 1200),
        url: s.url
      };
    });

    return {
      subject: String(d.subject).slice(0, 180),
      preheader: typeof d.preheader === 'string' ? d.preheader.slice(0, 300) : '',
      intro: String(d.intro).slice(0, 1600),
      stories: cleaned
    };
  }

  importFormEl.addEventListener('submit', function (event) {
    event.preventDefault();
    importErrorEl.hidden = true;
    try {
      var draft = parseReport(importJsonEl.value);
      var entry = Object.assign({
        id: 'local-' + Date.now(),
        created_at: new Date().toISOString(),
        mode: 'MANUAL IMPORT'
      }, draft);
      imports.unshift(entry);
      save(IMPORTS_KEY, imports);
      selectedId = entry.id;
      importJsonEl.value = '';
      render();
    } catch (err) {
      importErrorEl.textContent = 'Import failed: ' + err.message;
      importErrorEl.hidden = false;
    }
  });

  resetBtnEl.addEventListener('click', function () {
    decisions = {};
    imports = [];
    selectedId = null;
    save(DECISIONS_KEY, decisions);
    save(IMPORTS_KEY, imports);
    render();
  });

  function tick() {
    var now = Date.now();
    var changed = false;
    allDrafts().forEach(function (d) {
      if (d.status === 'scheduled' && d.scheduled) {
        var time = Date.parse(d.scheduled);
        if (!isNaN(time) && time <= now) {
          decisions[d.id] = Object.assign({}, decisions[d.id] || {}, { status: 'ready_for_delivery' });
          changed = true;
        }
      }
    });
    if (changed) {
      save(DECISIONS_KEY, decisions);
      render();
    }
  }

  function loadJson(url) {
    return fetch(url, { cache: 'no-store' }).then(function (res) {
      if (!res.ok) throw new Error('HTTP ' + res.status);
      return res.json();
    });
  }

  function init() {
    if (!decisions || typeof decisions !== 'object' || Array.isArray(decisions)) decisions = {};
    if (!Array.isArray(imports)) imports = [];
    render();

    Promise.all([
      loadJson(DATA_URL).catch(function () { return null; }),
      loadJson(STATUS_URL).catch(function () { return null; })
    ]).then(function (results) {
      var dataDoc = results[0];
      remoteStatus = results[1];
      remoteDrafts = dataDoc && Array.isArray(dataDoc.drafts) ? dataDoc.drafts : [];
      render();
    });

    window.setInterval(tick, 5000);
  }

  init();
})();
