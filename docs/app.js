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

  var statusBarEl = document.getElementById('status-bar');
  var reviewListEl = document.getElementById('review-list');
  var scheduledListEl = document.getElementById('scheduled-list');
  var reviewCountEl = document.getElementById('review-count');
  var scheduledCountEl = document.getElementById('scheduled-count');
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

  function renderCard(d) {
    var card = el('article', { class: 'card' });

    card.append(
      el('div', { class: 'card-top' },
        el('span', { class: 'badge ' + d.status }, STATUS_LABELS[d.status] || d.status),
        d.created_at ? el('span', { class: 'card-date' }, 'Created ' + formatDate(d.created_at)) : null
      ),
      el('h3', { class: 'card-subject' }, d.subject || 'Untitled draft'),
      d.preheader ? el('p', { class: 'card-preheader' }, d.preheader) : null,
      d.intro ? el('p', { class: 'card-intro' }, d.intro) : null
    );

    var storyList = el('div', { class: 'story-list' });
    d.stories.forEach(function (s) {
      if (!s || typeof s !== 'object') return;
      var story = el('article', { class: 'story' },
        el('h4', null, s.heading || ''),
        el('p', null, s.summary || '')
      );
      if (isValidBlogUrl(s.url)) {
        story.append(el('a', { href: s.url, target: '_blank', rel: 'noopener' }, 'View source \u2197'));
      }
      storyList.append(story);
    });
    card.append(storyList);

    card.append(renderActions(d));
    return card;
  }

  function renderActions(d) {
    var area = el('div', { class: 'card-actions' });
    var errorEl = el('p', { class: 'error', hidden: true });

    function fail(message) {
      errorEl.textContent = message;
      errorEl.hidden = false;
    }

    if (d.status === 'pending' || d.status === 'rejected') {
      var notes = el('textarea', { id: 'notes-' + d.id, placeholder: 'Optional notes for the editorial team' });
      notes.value = d.notes || '';
      var notesLabel = el('label', { for: 'notes-' + d.id }, 'Reviewer notes');
      area.append(
        notesLabel,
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
      var when = el('input', { type: 'datetime-local', id: 'when-' + d.id, required: true });
      area.append(
        el('label', { for: 'when-' + d.id }, 'Send date and time (your local time)'),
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
        ),
        d.notes ? el('p', { class: 'meta' }, 'Notes: ' + d.notes) : null
      );
    } else if (d.status === 'scheduled') {
      area.append(
        el('p', null, 'Scheduled for ' + formatDate(d.scheduled) + ' (your local time).'),
        el('p', { class: 'meta' }, 'UTC: ' + d.scheduled),
        d.notes ? el('p', { class: 'meta' }, 'Notes: ' + d.notes) : null,
        el('div', { class: 'actions' },
          el('button', {
            type: 'button',
            class: 'btn secondary',
            onclick: function () { setDecision(d.id, { status: 'approved', scheduled: null }); }
          }, 'Cancel schedule')
        )
      );
    } else if (d.status === 'ready_for_delivery') {
      area.append(
        el('p', null, 'Scheduled time reached. Ready for delivery. No email was sent.'),
        d.notes ? el('p', { class: 'meta' }, 'Notes: ' + d.notes) : null
      );
    } else {
      area.append(el('p', { class: 'hint' }, 'Unknown draft status: ' + d.status));
    }

    return area;
  }

  function renderSection(listEl, countEl, drafts, emptyText) {
    listEl.replaceChildren();
    countEl.textContent = drafts.length + (drafts.length === 1 ? ' draft' : ' drafts');
    if (!drafts.length) {
      listEl.append(el('p', { class: 'empty-state' }, emptyText));
      return;
    }
    drafts.forEach(function (d) {
      listEl.append(renderCard(d));
    });
  }

  function scheduledRank(d) {
    if (d.status === 'ready_for_delivery') return 0;
    if (d.status === 'scheduled') return 1;
    return 2;
  }

  function render() {
    var drafts = allDrafts();
    var review = drafts.filter(function (d) {
      return d.status === 'pending' || d.status === 'rejected';
    });
    var scheduled = drafts.filter(function (d) {
      return d.status === 'approved' || d.status === 'scheduled' || d.status === 'ready_for_delivery';
    });
    scheduled.sort(function (a, b) {
      var rank = scheduledRank(a) - scheduledRank(b);
      if (rank !== 0) return rank;
      if (a.status === 'scheduled' && b.status === 'scheduled') {
        return String(a.scheduled || '').localeCompare(String(b.scheduled || ''));
      }
      return String(b.created_at).localeCompare(String(a.created_at));
    });

    renderStatus();
    renderSection(reviewListEl, reviewCountEl, review,
      'No drafts are waiting for review. New agent drafts will appear here.');
    renderSection(scheduledListEl, scheduledCountEl, scheduled,
      'No approved or scheduled drafts yet. Approve a draft to move it here.');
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
