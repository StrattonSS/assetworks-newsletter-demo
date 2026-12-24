(function () {
  'use strict';

  var DATA_URL = 'data/drafts.json';
  var STATUS_URL = 'data/status.json';
  var DECISIONS_KEY = 'aw-editorial-decisions-v1';
  var IMPORTS_KEY = 'aw-editorial-imports-v2';
  var API_CONFIG_KEY = 'aw-editorial-api-v1';
  var DEFAULT_API_URL = 'https://assetworks-newsletter-demo.vercel.app';
  var PICKS_KEY = 'aw-editorial-picks-v1';

  var STATUS_LABELS = {
    pending: 'Pending review',
    approved: 'Approved',
    rejected: 'Revisions requested',
    scheduled: 'Scheduled',
    send_failed: 'Send failed',
    sent: 'Sent',
    ready_for_delivery: 'Ready for delivery'
  };

  var remoteDrafts = [];
  var remoteStatus = null;
  var localDecisions = load(DECISIONS_KEY, {});
  var decisions = localDecisions;
  var syncMsg = '';
  var syncTone = '';
  var imports = load(IMPORTS_KEY, []);
  var editing = {};
  var revising = {};
  var revErrors = {};
  var sendingOpen = {};
  var sending = {};
  var sendErrors = {};
  var sendResults = {};
  var sendDrafts = {};
  var localApi = false;
  var localAiReady = false;
  var localEmailReady = false;
  var localServer = false;
  var apiMode = 'static';
  var apiConfig = load(API_CONFIG_KEY, { apiUrl: '', token: '', username: '' });
  var apiRunReady = false;
  var apiConnectMsg = '';
  var apiConnectTone = '';
  var demoLogin = null;
  var demoUser = '';
  var demoPass = '';
  var connectOpen = false;
  var autoConnecting = false;
  var runPollTimer = null;
  var runningAgent = false;
  var runAgentMsg = '';
  var runAgentTone = '';
  var picks = load(PICKS_KEY, { stories: {}, spotlight: {}, events: {}, notes: '' });
  var compiling = false;
  var compileMsg = '';
  var compileTone = '';
  var compilePollTimer = null;
  var dragState = null;

  var statusBarEl = document.getElementById('status-bar');
  var pipelineEl = document.getElementById('pipeline');
  var agentMetaEl = document.getElementById('agent-meta');
  var historyListEl = document.getElementById('history-list');
  var historyCountEl = document.getElementById('history-count');
  var emailModalEl = document.getElementById('email-modal');
  var emailPreviewEl = document.getElementById('email-preview');
  var emailCloseEl = document.getElementById('email-close');
  var lastFocus = null;
  var reviewListEl = document.getElementById('review-list');
  var scheduledListEl = document.getElementById('scheduled-list');
  var reviewCountEl = document.getElementById('review-count');
  var scheduledCountEl = document.getElementById('scheduled-count');
  var importFormEl = document.getElementById('import-form');
  var importJsonEl = document.getElementById('import-json');
  var importErrorEl = document.getElementById('import-error');
  var resetBtnEl = document.getElementById('reset-btn');
  var statReviewEl = document.getElementById('stat-review');
  var statScheduledEl = document.getElementById('stat-scheduled');
  var runAgentBtnEl = document.getElementById('run-agent-btn');
  var runAgentLinkEl = document.getElementById('run-agent-link');
  var runAgentMsgEl = document.getElementById('run-agent-msg');
  var connectPanelEl = document.getElementById('connect-panel');
  var apiUrlFieldEl = document.getElementById('api-url-field');
  var apiUrlEl = document.getElementById('api-url');
  var apiUrlChangeEl = document.getElementById('api-url-change');
  var apiUsernameEl = document.getElementById('api-username');
  var apiPasswordEl = document.getElementById('api-password');
  var apiSaveEl = document.getElementById('api-save');
  var apiHideEl = document.getElementById('api-hide');
  var apiChangeEl = document.getElementById('api-change');
  var apiSignoutEl = document.getElementById('api-signout');
  var connectUserEl = document.getElementById('connect-user');
  var connectNoteEl = document.getElementById('connect-note');
  var apiMsgEl = document.getElementById('api-msg');
  var apiDemoEl = document.getElementById('api-demo');
  var apiDemoUserEl = document.getElementById('api-demo-user');
  var apiDemoPassEl = document.getElementById('api-demo-pass');
  var apiDemoFillEl = document.getElementById('api-demo-fill');
  var compileTrayEl = document.getElementById('compile-tray');
  var compileSummaryEl = document.getElementById('compile-summary');
  var compileNotesEl = document.getElementById('compile-notes');
  var compileBuildEl = document.getElementById('compile-build');
  var compileClearEl = document.getElementById('compile-clear');
  var compileMsgEl = document.getElementById('compile-msg');
  var syncNoteEl = document.getElementById('sync-note');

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

  function trimUrl(value) {
    return String(value || '').trim().replace(/\/+$/, '');
  }

  function validApiUrl(value) {
    return /^https:\/\/[^\s]+$/i.test(value) || /^http:\/\/(127\.0\.0\.1|localhost)(:\d+)?$/i.test(value);
  }

  function renderConnect() {
    if (!connectPanelEl) return;
    var connectedRemote = apiMode === 'remote' && localApi;
    var showPanel = !localServer && !autoConnecting && (!connectedRemote || connectOpen);
    connectPanelEl.hidden = !showPanel;
    if (connectNoteEl) connectNoteEl.hidden = !(connectedRemote && !connectOpen && !localServer);
    if (connectUserEl) connectUserEl.textContent = apiConfig.username ? 'Signed in as ' + apiConfig.username + '.' : '';
    if (apiHideEl) apiHideEl.hidden = !(connectedRemote && connectOpen);
    if (apiDemoEl) {
      apiDemoEl.hidden = !(demoLogin === true && showPanel);
      if (apiDemoUserEl) apiDemoUserEl.textContent = demoUser;
      if (apiDemoPassEl) apiDemoPassEl.textContent = demoPass;
    }
    if (!apiMsgEl) return;
    apiMsgEl.textContent = apiConnectMsg;
    apiMsgEl.className = 'run-msg' + (apiConnectTone ? ' ' + apiConnectTone : '');
  }

  function probeDemoLogin(url) {
    var base = trimUrl(url);
    if (!base || !validApiUrl(base)) {
      demoLogin = null;
      renderConnect();
      return;
    }
    fetch(base + '/api/desk?action=health', { cache: 'no-store' }).then(function (res) {
      return res.json().catch(function () { return null; });
    }).then(function (js) {
      if (js && js.demo_login) {
        demoLogin = true;
        demoUser = text(js.demo_username);
        demoPass = text(js.demo_password);
      } else {
        demoLogin = false;
      }
    }).catch(function () {
      demoLogin = null;
    }).then(function () {
      renderConnect();
    });
  }

  function authHeaders(extra) {
    var headers = Object.assign({}, extra || {});
    if (apiConfig.token) headers.Authorization = 'Bearer ' + apiConfig.token;
    return headers;
  }

  function applyRemoteSession(js, base, token, username) {
    var caps = js && js.capabilities && typeof js.capabilities === 'object' ? js.capabilities : (js || {});
    apiConfig = { apiUrl: base, token: token, username: username || js.username || '' };
    save(API_CONFIG_KEY, apiConfig);
    apiMode = 'remote';
    localApi = true;
    localServer = false;
    localEmailReady = !!caps.email_ready;
    localAiReady = false;
    apiRunReady = !!caps.run_ready;
    apiConnectMsg = '';
    apiConnectTone = '';
    connectOpen = false;
    autoConnecting = false;
    render();
    renderConnect();
    loadDesk();
  }

  function loginRemote(url, username, password) {
    var base = trimUrl(url);
    return fetch(base + '/api/desk', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ action: 'login', username: username, password: password })
    }).then(function (res) {
      return res.json().catch(function () {
        return { ok: false, error: 'The API URL did not return JSON (HTTP ' + res.status + '). Check the URL.' };
      });
    }).then(function (js) {
      if (!js || !js.ok || !js.token) throw new Error((js && js.error) || 'Could not sign in.');
      applyRemoteSession(js, base, js.token, js.username || username);
      return js;
    });
  }

  function resumeRemote(url, token) {
    var base = trimUrl(url);
    return fetch(base + '/api/desk?action=health', {
      cache: 'no-store',
      headers: { Authorization: 'Bearer ' + token }
    }).then(function (res) {
      return res.json().catch(function () {
        return { ok: false, error: 'The API URL did not return JSON (HTTP ' + res.status + '). Check the URL.' };
      });
    }).then(function (js) {
      if (js && js.ok && js.authenticated) {
        applyRemoteSession(js, base, token, js.username || apiConfig.username || '');
        return js;
      }
      throw new Error((js && js.error) || 'Sign in again.');
    });
  }

  function signOutRemote(message) {
    apiConfig = { apiUrl: apiConfig.apiUrl || '', token: '', username: '' };
    save(API_CONFIG_KEY, apiConfig);
    apiMode = 'static';
    localApi = false;
    apiRunReady = false;
    localEmailReady = false;
    connectOpen = false;
    apiConnectMsg = message || 'Signed out.';
    apiConnectTone = message ? 'error' : 'hint';
    if (apiUsernameEl) apiUsernameEl.value = '';
    if (apiPasswordEl) apiPasswordEl.value = '';
    loadData();
    renderConnect();
    renderSync();
  }

  function expireSession(res) {
    if (apiMode === 'remote' && localApi) {
      signOutRemote('Your session ended. Sign in again.');
    }
    return res;
  }

  function deskPost(action, payload) {
    var body = Object.assign({ action: action }, payload || {});
    if (apiMode === 'remote') {
      return fetch(trimUrl(apiConfig.apiUrl) + '/api/desk', {
        method: 'POST',
        headers: authHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify(body)
      }).then(function (res) {
        if (res.status === 401) return expireSession(res);
        return res;
      });
    }
    return fetch('api/' + action, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload || {})
    });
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

  function appendAll(node) {
    for (var i = 1; i < arguments.length; i++) addChild(node, arguments[i]);
    return node;
  }

  function isValidHttpUrl(value) {
    if (typeof value !== 'string') return false;
    try {
      var u = new URL(value);
      return u.protocol === 'https:' || u.protocol === 'http:';
    } catch (err) {
      return false;
    }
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

  function formatDay(value) {
    if (!value) return '';
    var date = new Date(String(value) + 'T12:00:00Z');
    if (isNaN(date.getTime())) return String(value);
    return date.toLocaleDateString([], { dateStyle: 'medium', timeZone: 'UTC' });
  }

  function text(value, fallback) {
    return typeof value === 'string' ? value : (fallback || '');
  }

  function normalizeStory(s) {
    if (!s || typeof s !== 'object') return null;
    return {
      heading: text(s.heading),
      summary: text(s.summary),
      reason: text(s.reason),
      cta: text(s.cta),
      url: text(s.url),
      source_title: text(s.source_title),
      published: text(s.published),
      from_archive: s.from_archive === true
    };
  }

  function safeHttpUrl(value) {
    if (typeof value !== 'string') return '';
    try {
      var u = new URL(value);
      return (u.protocol === 'https:' || u.protocol === 'http:') ? value : '';
    } catch (err) {
      return '';
    }
  }

  function normalizeEvents(list) {
    if (!Array.isArray(list)) return [];
    return list.filter(function (e) {
      return e && typeof e === 'object' && typeof e.title === 'string' && e.title.trim();
    }).slice(0, 3).map(function (e) {
      return {
        title: text(e.title),
        date: text(e.date),
        location: text(e.location),
        description: text(e.description),
        url: safeHttpUrl(e.url)
      };
    });
  }

  function normalizeSpotlight(s) {
    if (!s || typeof s !== 'object' || !text(s.heading).trim()) return null;
    return {
      heading: text(s.heading),
      summary: text(s.summary),
      reason: text(s.reason),
      cta: text(s.cta),
      product: text(s.product),
      url: text(s.url)
    };
  }

  var CONTACT_URL = 'https://www.goassetworks.com/contact-us';

  function cleanEmail(value) {
    var email = text(value).trim();
    return /^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$/.test(email) ? email : '';
  }

  function normalizeContact(c) {
    if (!c || typeof c !== 'object' || !text(c.heading).trim()) return null;
    if (safeHttpUrl(text(c.url)) !== CONTACT_URL) return null;
    var phone = text(c.phone).trim();
    return {
      heading: text(c.heading),
      summary: text(c.summary),
      button: text(c.button) || 'Let\u2019s talk',
      url: CONTACT_URL,
      phone: phone,
      phone_href: phone.replace(/[^0-9+]/g, ''),
      sales_email: cleanEmail(c.sales_email),
      support_email: cleanEmail(c.support_email),
      address: text(c.address).trim()
    };
  }

  function allDrafts() {
    var merged = imports.concat(remoteDrafts)
      .filter(function (d) {
        return d && typeof d === 'object' && typeof d.id === 'string';
      })
      .map(function (d) {
        var decision = decisions[d.id] || {};
        var revisedAt = text(d.revised_at);
        var editsAt = text(decision.edits_at);
        var staleEdits = !!(revisedAt && editsAt && Date.parse(editsAt) < Date.parse(revisedAt));
        var edits = (!staleEdits && decision.edits && typeof decision.edits === 'object') ? decision.edits : null;

        var subject = text(d.subject);
        var preheader = text(d.preheader);
        var intro = text(d.intro);
        var stories = (Array.isArray(d.stories) ? d.stories : []).map(normalizeStory).filter(Boolean);

        if (edits) {
          if (typeof edits.subject === 'string' && edits.subject.trim()) subject = edits.subject;
          if (typeof edits.preheader === 'string') preheader = edits.preheader;
          if (typeof edits.intro === 'string' && edits.intro.trim()) intro = edits.intro;
          if (Array.isArray(edits.stories)) {
            edits.stories.forEach(function (es, i) {
              if (!stories[i] || !es || typeof es !== 'object') return;
              if (typeof es.heading === 'string' && es.heading.trim()) stories[i].heading = es.heading;
              if (typeof es.summary === 'string' && es.summary.trim()) stories[i].summary = es.summary;
            });
          }
        }

        var originalUrls = stories.map(function (s) { return s.url; });
        var order = decision.order;
        var reordered = false;
        if (Array.isArray(order) && order.length && stories.length > 1) {
          var byUrl = {};
          stories.forEach(function (s) { byUrl[s.url] = s; });
          var ordered = [];
          var used = {};
          order.forEach(function (url) {
            if (typeof url === 'string' && byUrl[url] && !used[url]) {
              ordered.push(byUrl[url]);
              used[url] = true;
            }
          });
          stories.forEach(function (s) {
            if (!used[s.url]) {
              ordered.push(s);
              used[s.url] = true;
            }
          });
          if (ordered.length === stories.length) {
            reordered = ordered.some(function (s, i) { return s.url !== originalUrls[i]; });
            stories = ordered;
          }
        }

        var status = decision.status || d.status || 'pending';
        var notes = typeof decision.notes === 'string' ? decision.notes : text(d.notes);
        var revisedAfterRequest = !!(revisedAt && d.revision && (status === 'rejected') &&
          (!decision.at || Date.parse(revisedAt) >= Date.parse(decision.at)));
        if (revisedAfterRequest) status = 'pending';

        return {
          id: d.id,
          created_at: text(d.created_at),
          mode: text(d.mode),
          subject: subject,
          preheader: preheader,
          intro: intro,
          stories: stories,
          events: normalizeEvents(d.events),
          events_url: safeHttpUrl(text(d.events_url)) || 'https://www.goassetworks.com/events',
          spotlight: normalizeSpotlight(d.spotlight),
          contact: normalizeContact(d.contact),
          status: status,
          notes: notes,
          scheduled: decision.scheduled !== undefined ? decision.scheduled : (d.scheduled || null),
          recipients: Array.isArray(decision.recipients) ? decision.recipients : (Array.isArray(d.recipients) ? d.recipients : []),
          sent_at: text(decision.sent_at),
          sent_count: typeof decision.sent_count === 'number' ? decision.sent_count : 0,
          send_error: text(decision.send_error),
          revision: typeof d.revision === 'number' && d.revision > 0 ? d.revision : 0,
          revised_at: revisedAt,
          last_notes: revisedAfterRequest ? notes : text(d.last_notes),
          change_summary: text(d.change_summary),
          reordered: reordered,
          compiled_from: Array.isArray(d.compiled_from) ? d.compiled_from.filter(function (x) { return x && typeof x === 'object'; }) : [],
          edited: !!edits,
          edited_at: edits ? editsAt : ''
        };
      });
    merged.sort(function (a, b) {
      return String(b.created_at).localeCompare(String(a.created_at));
    });
    return merged;
  }

  function normalizeDecisions(raw) {
    var out = {};
    if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return out;
    Object.keys(raw).forEach(function (id) {
      var value = raw[id];
      if (value && typeof value === 'object' && !Array.isArray(value)) out[id] = value;
    });
    return out;
  }

  function persistDecision(id, patch) {
    var hadBefore = Object.prototype.hasOwnProperty.call(decisions, id);
    var before = hadBefore ? Object.assign({}, decisions[id]) : null;
    decisions[id] = Object.assign({}, decisions[id] || {}, { at: new Date().toISOString() }, patch);
    if (!localApi) {
      localDecisions[id] = decisions[id];
      save(DECISIONS_KEY, localDecisions);
      render();
      return Promise.resolve(true);
    }
    syncMsg = 'Saving...';
    syncTone = 'hint';
    render();
    return deskPost('decision', { draft_id: id, patch: patch }).then(function (res) {
      return res.json().catch(function () { return { ok: false, error: 'HTTP ' + res.status }; });
    }).then(function (js) {
      if (!js || !js.ok) throw new Error((js && js.error) || 'Unknown error');
      decisions = normalizeDecisions(js.decisions);
      syncMsg = 'Saved for the team at ' + new Date().toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }) + '.';
      syncTone = 'ok';
      render();
      return true;
    }).catch(function (err) {
      if (hadBefore) decisions[id] = before;
      else delete decisions[id];
      syncMsg = 'Could not save the change: ' + (err.message || String(err));
      syncTone = 'error';
      render();
      return false;
    });
  }

  function setDecision(id, patch) {
    return persistDecision(id, patch);
  }

  function renderSync() {
    if (!syncNoteEl) return;
    var message = syncMsg;
    var tone = syncTone;
    if (!message) {
      if (localApi) {
        message = 'Team save is on. Edits, approvals, story order, and schedules are saved for everyone connected to this desk.';
      } else {
        message = 'Not signed in. Edits and schedules stay in this browser only. Sign in to the desk API to save them for the team.';
      }
      tone = 'hint';
    }
    syncNoteEl.textContent = message;
    syncNoteEl.className = 'sync-note' + (tone ? ' ' + tone : '');
  }

  function clearDropMarks() {
    document.querySelectorAll('.story.drop-before, .story.drop-after').forEach(function (node) {
      node.classList.remove('drop-before', 'drop-after');
    });
  }

  function setOrder(draftId, urls) {
    return persistDecision(draftId, { order: Array.isArray(urls) && urls.length ? urls : null });
  }

  function orderUrls(d) {
    return d.stories.map(function (s) { return s.url; });
  }

  function moveStoryStep(d, index, delta) {
    var urls = orderUrls(d);
    var target = index + delta;
    if (target < 0 || target >= urls.length) return;
    var moved = urls.splice(index, 1)[0];
    urls.splice(target, 0, moved);
    setOrder(d.id, urls);
  }

  function reorderStory(d, fromUrl, toUrl, before) {
    var urls = orderUrls(d);
    var from = urls.indexOf(fromUrl);
    if (from === -1 || fromUrl === toUrl || urls.indexOf(toUrl) === -1) return;
    urls.splice(from, 1);
    var at = urls.indexOf(toUrl);
    if (!before) at += 1;
    urls.splice(at, 0, fromUrl);
    dragState = null;
    setOrder(d.id, urls);
  }

  function normalizePicks() {
    if (!picks || typeof picks !== 'object' || Array.isArray(picks)) picks = {};
    if (!picks.stories || typeof picks.stories !== 'object' || Array.isArray(picks.stories)) picks.stories = {};
    if (!picks.spotlight || typeof picks.spotlight !== 'object' || Array.isArray(picks.spotlight)) picks.spotlight = {};
    if (!picks.events || typeof picks.events !== 'object' || Array.isArray(picks.events)) picks.events = {};
    if (typeof picks.notes !== 'string') picks.notes = '';
  }

  function savePicks() {
    save(PICKS_KEY, picks);
  }

  function isStoryPicked(draftId, url) {
    var list = picks.stories && picks.stories[draftId];
    return Array.isArray(list) && list.indexOf(url) !== -1;
  }

  function isSpotlightPicked(draftId) {
    return !!(picks.spotlight && picks.spotlight[draftId]);
  }

  function isEventsPicked(draftId) {
    return !!(picks.events && picks.events[draftId]);
  }

  function pickControl(labelText, checked, onchange) {
    var input = el('input', { type: 'checkbox', onchange: onchange });
    input.checked = !!checked;
    return el('label', { class: 'pick-control' }, input, ' ', labelText);
  }

  function pickInfo(drafts) {
    var byId = {};
    drafts.forEach(function (d) { byId[d.id] = d; });
    var seenUrls = {};
    var selections = [];
    var storyCount = 0;
    var spotlightPicked = false;
    var eventsPicked = false;
    var ids = [];
    ['stories', 'spotlight', 'events'].forEach(function (kind) {
      Object.keys(picks[kind] || {}).forEach(function (id) {
        if (ids.indexOf(id) === -1) ids.push(id);
      });
    });
    ids.forEach(function (id) {
      var d = byId[id];
      if (!d) return;
      var group = { draft_id: id, stories: [], spotlight: false, events: false };
      var pickedList = Array.isArray(picks.stories[id]) ? picks.stories[id] : [];
      d.stories.forEach(function (s) {
        if (pickedList.indexOf(s.url) === -1 || seenUrls[s.url]) return;
        seenUrls[s.url] = true;
        group.stories.push(s.url);
        storyCount += 1;
      });
      if (picks.spotlight[id] && d.spotlight && d.spotlight.url) {
        group.spotlight = true;
        spotlightPicked = true;
      }
      if (picks.events[id] && d.events && d.events.length) {
        group.events = true;
        eventsPicked = true;
      }
      if (group.stories.length || group.spotlight || group.events) selections.push(group);
    });
    return {
      selections: selections,
      storyCount: storyCount,
      draftCount: selections.length,
      spotlight: spotlightPicked,
      events: eventsPicked
    };
  }

  function togglePickStory(draftId, url) {
    normalizePicks();
    var list = Array.isArray(picks.stories[draftId]) ? picks.stories[draftId].slice() : [];
    var at = list.indexOf(url);
    if (at !== -1) {
      list.splice(at, 1);
    } else {
      if (pickInfo(allDrafts()).storyCount >= 5) {
        compileMsg = 'You can pick up to 5 highlights. Remove one first.';
        compileTone = 'error';
        render();
        return;
      }
      list.push(url);
    }
    if (list.length) picks.stories[draftId] = list;
    else delete picks.stories[draftId];
    savePicks();
    compileMsg = '';
    compileTone = '';
    render();
  }

  function togglePickSpotlight(draftId) {
    normalizePicks();
    if (picks.spotlight[draftId]) {
      delete picks.spotlight[draftId];
    } else {
      picks.spotlight = {};
      picks.spotlight[draftId] = true;
    }
    savePicks();
    compileMsg = '';
    compileTone = '';
    render();
  }

  function togglePickEvents(draftId) {
    normalizePicks();
    if (picks.events[draftId]) delete picks.events[draftId];
    else picks.events[draftId] = true;
    savePicks();
    compileMsg = '';
    compileTone = '';
    render();
  }

  function clearPicks() {
    normalizePicks();
    picks = { stories: {}, spotlight: {}, events: {}, notes: '' };
    savePicks();
    compileMsg = '';
    compileTone = '';
    render();
  }

  function renderCompileTray() {
    if (!compileTrayEl) return;
    var info = pickInfo(allDrafts());
    var hasPicks = info.selections.length > 0;
    var visible = hasPicks || compiling || !!compileMsg;
    compileTrayEl.hidden = !visible;
    if (!visible) return;
    if (compileSummaryEl) {
      if (hasPicks) {
        var parts = [info.storyCount + (info.storyCount === 1 ? ' highlight' : ' highlights')];
        if (info.spotlight) parts.push('1 spotlight');
        if (info.events) parts.push('events');
        compileSummaryEl.textContent = 'Selected: ' + parts.join(' + ') + ' from ' + info.draftCount + (info.draftCount === 1 ? ' draft' : ' drafts') + '.';
      } else {
        compileSummaryEl.textContent = 'Pick highlights from any daily draft to start a combined issue.';
      }
    }
    if (compileNotesEl && compileNotesEl.value !== picks.notes) compileNotesEl.value = picks.notes;
    if (compileClearEl) compileClearEl.hidden = !hasPicks;
    if (compileBuildEl) {
      compileBuildEl.hidden = !hasPicks;
      compileBuildEl.disabled = !!compiling;
      compileBuildEl.textContent = compiling ? 'Building combined draft...' : 'Build combined draft';
    }
    if (compileMsgEl) {
      var message = compiling
        ? (apiMode === 'remote'
            ? 'Building the combined draft on GitHub. This takes about 1 to 2 minutes.'
            : 'Combining the picks into one draft. This takes about 10-30 seconds.')
        : compileMsg;
      compileMsgEl.textContent = message;
      compileMsgEl.className = 'run-msg' + (compileTone ? ' ' + compileTone : '');
    }
  }

  function compiledIds(drafts) {
    return (drafts || []).filter(function (d) {
      return d && typeof d.id === 'string' && d.id.indexOf('compiled-') === 0;
    }).map(function (d) { return d.id; });
  }

  function finishCompileSuccess() {
    window.clearInterval(compilePollTimer);
    compilePollTimer = null;
    compiling = false;
    picks = { stories: {}, spotlight: {}, events: {}, notes: '' };
    savePicks();
    compileMsg = 'Combined draft created. Review it in Ready for review.';
    compileTone = 'ok';
    loadData();
  }

  function waitForCompile(beforeIds, beforeAt) {
    var tries = 0;
    window.clearInterval(compilePollTimer);
    compilePollTimer = window.setInterval(function () {
      tries += 1;
      Promise.all([
        loadJson(DATA_URL).catch(function () { return null; }),
        loadJson(STATUS_URL).catch(function () { return null; })
      ]).then(function (results) {
        var dataDoc = results[0];
        var status = results[1];
        var drafts = dataDoc && Array.isArray(dataDoc.drafts) ? dataDoc.drafts : [];
        var last = status && status.last_compile && typeof status.last_compile === 'object' ? status.last_compile : {};
        var at = String(last.at || '');
        var newIds = compiledIds(drafts).filter(function (id) { return beforeIds.indexOf(id) === -1; });
        if (at !== beforeAt && last.status === 'failed') {
          window.clearInterval(compilePollTimer);
          compilePollTimer = null;
          compiling = false;
          compileMsg = 'The combined draft failed on GitHub. No draft was created. See the run history.';
          compileTone = 'error';
          render();
          return;
        }
        if (newIds.length || (at !== beforeAt && last.status === 'success' && last.draft_id)) {
          finishCompileSuccess();
          return;
        }
        if (tries >= 36) {
          window.clearInterval(compilePollTimer);
          compilePollTimer = null;
          compiling = false;
          compileMsg = 'The combined draft is still building on GitHub. Refresh the page in a minute to see it.';
          compileTone = 'hint';
          render();
        }
      });
    }, 5000);
  }

  function buildCombined() {
    if (compiling) return;
    normalizePicks();
    var info = pickInfo(allDrafts());
    compileMsg = '';
    compileTone = '';
    if (!info.selections.length) return;
    if (!localApi) {
      compileMsg = 'Sign in above to build a combined draft.';
      compileTone = 'error';
      render();
      return;
    }
    if (apiMode === 'remote' && !apiRunReady) {
      compileMsg = 'The backend has no GitHub token. Add GITHUB_TOKEN in Vercel and redeploy.';
      compileTone = 'error';
      render();
      return;
    }
    if (apiMode === 'local' && !localAiReady) {
      compileMsg = 'No model key found. Add GROQ_API_KEY or OPENROUTER_API_KEY to .env and restart server.py.';
      compileTone = 'error';
      render();
      return;
    }
    compiling = true;
    var payload = { selections: info.selections, notes: picks.notes || '' };
    render();
    if (apiMode === 'remote') {
      var beforeIds = compiledIds(remoteDrafts);
      var status = remoteStatus || {};
      var last = status.last_compile && typeof status.last_compile === 'object' ? status.last_compile : {};
      var beforeAt = String(last.at || '');
      deskPost('compile', payload).then(function (res) {
        return res.json().catch(function () { return { ok: false, error: 'HTTP ' + res.status }; });
      }).then(function (js) {
        if (!js || !js.ok) throw new Error((js && js.error) || 'Unknown error');
        waitForCompile(beforeIds, beforeAt);
      }).catch(function (err) {
        compiling = false;
        compileMsg = err.message || String(err);
        compileTone = 'error';
        render();
      });
      return;
    }
    deskPost('compile', payload).then(function (res) {
      return res.json().catch(function () { return { ok: false, error: 'HTTP ' + res.status }; });
    }).then(function (js) {
      if (!js || !js.ok) throw new Error((js && js.error) || 'Unknown error');
      compiling = false;
      picks = { stories: {}, spotlight: {}, events: {}, notes: '' };
      savePicks();
      compileMsg = 'Combined draft created. Review it in Ready for review.';
      compileTone = 'ok';
      return loadData();
    }).catch(function (err) {
      compiling = false;
      compileMsg = err.message || String(err);
      compileTone = 'error';
      render();
    });
  }

  function renderRunAgent() {
    if (!runAgentBtnEl) return;
    runAgentBtnEl.hidden = !localApi;
    if (runAgentLinkEl) runAgentLinkEl.hidden = localApi;
    runAgentBtnEl.textContent = runningAgent ? 'Running agent...' : 'Run agent now';
    runAgentBtnEl.disabled = !!runningAgent;
    if (runAgentMsgEl) {
      var message = runningAgent
        ? (apiMode === 'remote'
            ? 'The agent is running on GitHub. This takes about 1 to 2 minutes.'
            : 'Reading official posts, events, and products. This takes about 30-60 seconds.')
        : runAgentMsg;
      var tone = runAgentTone;
      if (!localApi && !message) {
        message = 'Sign in above to run the agent here, or open the workflow page on GitHub.';
        tone = 'hint';
      }
      runAgentMsgEl.textContent = message;
      runAgentMsgEl.className = 'run-msg' + (tone ? ' ' + tone : '');
    }
  }

  function renderStatus() {
    var s = remoteStatus || {};
    var message;
    var tone = 'idle';
    if (!s.last_run || !s.status || s.status === 'never') {
      message = 'No scheduled agent run yet. The sample draft is shown. The agent runs every day on GitHub Actions.';
    } else if (s.status === 'success') {
      tone = 'ok';
      message = 'Last agent run: ' + formatDate(s.last_run) + '. A new draft was published.';
      if (s.work && s.work.archive_fallback) {
        message += ' No new blog posts, so the draft uses recent posts, events, and a product spotlight.';
      }
    } else if (s.status === 'no_new_posts') {
      message = 'Last agent run: ' + formatDate(s.last_run) + '. No new posts since the last draft.';
    } else if (s.status === 'failed') {
      tone = 'bad';
      message = 'Last agent run: ' + formatDate(s.last_run) + '. The agent run failed. No draft was created.';
    } else {
      message = 'Last agent run: ' + formatDate(s.last_run) + '.';
    }
    statusBarEl.replaceChildren(
      el('span', { class: 'status-dot ' + tone, 'aria-hidden': 'true' }),
      el('span', null, message)
    );
  }

  function renderStory(s, index, d, selectable) {
    var story = el('article', { class: 'story' });
    if (selectable && d) {
      story.append(el('p', { class: 'story-pick' },
        pickControl('Include in weekly issue', isStoryPicked(d.id, s.url), function () {
          togglePickStory(d.id, s.url);
        })));
    }
    var tools = null;
    if (d && d.stories && d.stories.length > 1) {
      var handle = el('span', {
        class: 'drag-handle',
        draggable: 'true',
        title: 'Drag to reorder',
        'aria-label': 'Drag to reorder story ' + (index + 1)
      }, '\u22ee\u22ee');
      handle.addEventListener('dragstart', function (ev) {
        dragState = { draftId: d.id, url: s.url };
        if (ev.dataTransfer) {
          ev.dataTransfer.effectAllowed = 'move';
          ev.dataTransfer.setData('text/plain', s.url);
        }
        story.classList.add('dragging');
      });
      handle.addEventListener('dragend', function () {
        dragState = null;
        story.classList.remove('dragging');
        clearDropMarks();
      });
      story.addEventListener('dragover', function (ev) {
        if (!dragState || dragState.draftId !== d.id || dragState.url === s.url) return;
        ev.preventDefault();
        if (ev.dataTransfer) ev.dataTransfer.dropEffect = 'move';
        var rect = story.getBoundingClientRect();
        var before = ev.clientY < rect.top + rect.height / 2;
        story.classList.toggle('drop-before', before);
        story.classList.toggle('drop-after', !before);
      });
      story.addEventListener('dragleave', function (ev) {
        if (ev.relatedTarget && story.contains(ev.relatedTarget)) return;
        story.classList.remove('drop-before', 'drop-after');
      });
      story.addEventListener('drop', function (ev) {
        if (!dragState || dragState.draftId !== d.id || dragState.url === s.url) return;
        ev.preventDefault();
        var rect = story.getBoundingClientRect();
        var before = ev.clientY < rect.top + rect.height / 2;
        var fromUrl = dragState.url;
        clearDropMarks();
        reorderStory(d, fromUrl, s.url, before);
      });
      tools = el('span', { class: 'story-tools' },
        el('button', {
          type: 'button', class: 'order-btn', title: 'Move up',
          'aria-label': 'Move story ' + (index + 1) + ' up',
          disabled: index === 0,
          onclick: function () { moveStoryStep(d, index, -1); }
        }, '\u2191'),
        el('button', {
          type: 'button', class: 'order-btn', title: 'Move down',
          'aria-label': 'Move story ' + (index + 1) + ' down',
          disabled: index === d.stories.length - 1,
          onclick: function () { moveStoryStep(d, index, 1); }
        }, '\u2193'),
        handle
      );
    }
    appendAll(story,
      el('div', { class: 'story-head' },
        el('span', { class: 'story-num', 'aria-hidden': 'true' }, String(index + 1)),
        el('h4', null, s.heading),
        tools
      ),
      el('p', null, s.summary)
    );
    if (s.reason) {
      story.append(el('p', { class: 'story-reason' },
        el('span', { class: 'story-reason-label' }, 'Why the agent picked it'),
        s.reason
      ));
    }
    var meta = el('div', { class: 'story-meta' });
    if (s.from_archive) meta.append(el('span', { class: 'archive-tag' }, 'From the archive'));
    if (s.published) meta.append(el('span', null, 'Published ' + formatDay(s.published)));
    if (isValidBlogUrl(s.url)) {
      meta.append(el('a', { href: s.url, target: '_blank', rel: 'noopener' }, 'Read the full article \u2197'));
    }
    if (meta.childNodes.length) story.append(meta);
    return story;
  }

  function renderRevised(d) {
    var version = d.revision + 1;
    return el('div', { class: 'revised-box' },
      el('p', { class: 'revised-title' },
        'Revised by the agent \u00b7 version ' + version +
        (d.revised_at ? ' \u00b7 ' + formatDate(d.revised_at) : '')
      ),
      d.last_notes ? el('p', { class: 'revised-notes' }, 'Review notes applied: \u201c' + d.last_notes + '\u201d') : null,
      d.change_summary ? el('p', { class: 'revised-change' }, d.change_summary) : null
    );
  }

  function renderEventsSection(d, selectable) {
    if (!d.events.length) return null;
    var list = el('div', { class: 'event-list' });
    d.events.forEach(function (e) {
      var item = el('div', { class: 'event-item' },
        el('p', { class: 'event-title' }, e.title),
        el('p', { class: 'event-meta' }, [e.date, e.location].filter(Boolean).join(' \u00b7 ')),
        e.description ? el('p', { class: 'event-desc' }, e.description) : null
      );
      if (isValidHttpUrl(e.url)) {
        item.append(el('p', { class: 'event-link' },
          el('a', { href: e.url, target: '_blank', rel: 'noopener' }, 'Event details \u2197')));
      }
      list.append(item);
    });
    return el('section', { class: 'extra-section' },
      selectable ? el('p', { class: 'pick-row' },
        pickControl('Include these events', isEventsPicked(d.id), function () { togglePickEvents(d.id); })) : null,
      el('h4', { class: 'extra-title' }, 'Upcoming events'),
      list,
      el('p', { class: 'extra-more' },
        el('a', { href: d.events_url, target: '_blank', rel: 'noopener' }, 'View the events calendar \u2197'))
    );
  }

  function renderSpotlightSection(d, selectable) {
    var s = d.spotlight;
    if (!s) return null;
    var block = el('section', { class: 'extra-section spotlight-section' },
      selectable ? el('p', { class: 'pick-row' },
        pickControl('Include this spotlight', isSpotlightPicked(d.id), function () { togglePickSpotlight(d.id); })) : null,
      el('p', { class: 'extra-kicker' }, 'Product spotlight'),
      el('h4', { class: 'extra-title' }, s.heading),
      s.summary ? el('p', { class: 'spotlight-summary' }, s.summary) : null
    );
    if (s.reason) {
      block.append(el('p', { class: 'story-reason spotlight-reason' },
        el('span', { class: 'story-reason-label' }, 'Why the agent picked it'),
        s.reason
      ));
    }
    var meta = el('div', { class: 'story-meta spotlight-meta' });
    if (s.product) meta.append(el('span', null, 'Product: ' + s.product));
    if (isValidHttpUrl(s.url)) {
      meta.append(el('a', { href: s.url, target: '_blank', rel: 'noopener' },
        (s.cta || 'Explore the product') + ' \u2197'));
    }
    if (meta.childNodes.length) block.append(meta);
    return block;
  }

  function renderContactSection(d) {
    var c = d.contact;
    if (!c) return null;
    var info = el('div', { class: 'contact-list' });
    if (c.address) info.append(el('p', { class: 'contact-line' },
      el('span', { class: 'contact-label' }, 'Office'), c.address));
    if (c.phone) info.append(el('p', { class: 'contact-line' },
      el('span', { class: 'contact-label' }, 'Phone'),
      el('a', { href: 'tel:' + c.phone_href }, c.phone)));
    if (c.sales_email) info.append(el('p', { class: 'contact-line' },
      el('span', { class: 'contact-label' }, 'Sales'),
      el('a', { href: 'mailto:' + c.sales_email }, c.sales_email)));
    if (c.support_email) info.append(el('p', { class: 'contact-line' },
      el('span', { class: 'contact-label' }, 'Support'),
      el('a', { href: 'mailto:' + c.support_email }, c.support_email)));
    var block = el('section', { class: 'extra-section contact-section' },
      el('p', { class: 'extra-kicker' }, 'Get in touch'),
      el('h4', { class: 'extra-title' }, c.heading),
      c.summary ? el('p', { class: 'contact-summary' }, c.summary) : null,
      el('div', { class: 'contact-actions' },
        el('a', { class: 'btn contact-btn', href: c.url, target: '_blank', rel: 'noopener' }, c.button))
    );
    if (info.childNodes.length) block.append(info);
    return block;
  }

  function renderCard(d, selectable) {
    var card = el('article', { class: 'card' });

    appendAll(card,
      el('div', { class: 'card-top' },
        el('div', { class: 'card-tags' },
          el('span', { class: 'badge ' + d.status }, STATUS_LABELS[d.status] || d.status),
          d.edited ? el('span', { class: 'tag edit-tag' }, 'Edited by reviewer') : null,
          d.revision > 0 ? el('span', { class: 'tag rev-tag' }, 'Agent revision ' + d.revision) : null,
          d.compiled_from && d.compiled_from.length
            ? el('span', { class: 'tag' }, 'Combined from ' + d.compiled_from.length + (d.compiled_from.length === 1 ? ' draft' : ' drafts'))
            : null,
          d.reordered ? el('span', { class: 'tag' }, 'Reordered by reviewer') : null
        ),
        d.created_at ? el('span', { class: 'card-date' }, 'Created ' + formatDate(d.created_at)) : null
      ),
      d.revision > 0 ? renderRevised(d) : null,
      el('h3', { class: 'card-subject' }, d.subject || 'Untitled draft'),
      d.preheader ? el('p', { class: 'card-preheader' },
        el('span', { class: 'field-label' }, 'Preview text: '), d.preheader) : null,
      d.intro ? el('p', { class: 'card-intro' }, d.intro) : null
    );

    if (d.stories.length) {
      var storyList = el('div', { class: 'story-list' });
      d.stories.forEach(function (s, i) {
        storyList.append(renderStory(s, i, d, selectable));
      });
      appendAll(card, storyList);
    }
    appendAll(card, renderEventsSection(d, selectable), renderSpotlightSection(d, selectable), renderContactSection(d));

    appendAll(card,renderActions(d));
    return card;
  }

  function renderActions(d) {
    var area = el('div', { class: 'card-actions' });
    var errorEl = el('p', { class: 'error', hidden: true });

    function fail(message) {
      errorEl.textContent = message;
      errorEl.hidden = false;
    }

    function addPreviewRow(includeEdit) {
      var row = el('div', { class: 'preview-row' },
        el('button', {
          type: 'button',
          class: 'btn outline',
          onclick: function () { openEmail(d); }
        }, 'Preview email'),
        el('button', {
          type: 'button',
          class: 'btn secondary',
          onclick: function () {
            sendingOpen[d.id] = !sendingOpen[d.id];
            render();
          }
        }, sendingOpen[d.id] ? 'Close send' : 'Send email')
      );
      if (includeEdit) {
        row.append(el('button', {
          type: 'button',
          class: 'btn secondary',
          onclick: function () {
            editing[d.id] = !editing[d.id];
            render();
          }
        }, editing[d.id] ? 'Close editor' : 'Edit draft'));
        if (d.edited) {
          row.append(el('button', {
            type: 'button',
            class: 'btn secondary',
            onclick: function () {
              editing[d.id] = false;
              setDecision(d.id, { edits: null, edits_at: null });
            }
          }, 'Undo edits'));
        }
      }
      if (d.reordered) {
        row.append(el('button', {
          type: 'button',
          class: 'btn secondary',
          onclick: function () { setOrder(d.id, null); }
        }, 'Reset order'));
      }
      appendAll(area,row);
    }

    function addEditForm() {
      var subjectIn = el('input', { type: 'text', id: 'edit-subject-' + d.id });
      subjectIn.value = d.subject;
      var preheaderIn = el('input', { type: 'text', id: 'edit-preheader-' + d.id });
      preheaderIn.value = d.preheader;
      var introIn = el('textarea', { id: 'edit-intro-' + d.id });
      introIn.value = d.intro;

      appendAll(area,
        el('p', { class: 'edit-hint' }, localApi ? 'Change the text, then save. Your edits are saved for the team and show up in the email preview and sends.' : 'Change the text, then save. Without a connected desk API, edits stay in this browser only.'),
        el('label', { for: 'edit-subject-' + d.id }, 'Subject'),
        subjectIn,
        el('label', { for: 'edit-preheader-' + d.id }, 'Preheader'),
        preheaderIn,
        el('label', { for: 'edit-intro-' + d.id }, 'Intro'),
        introIn
      );

      var storyFields = [];
      d.stories.forEach(function (s, i) {
        var headingIn = el('input', { type: 'text', id: 'edit-heading-' + d.id + '-' + i });
        headingIn.value = s.heading;
        var summaryIn = el('textarea', { id: 'edit-summary-' + d.id + '-' + i });
        summaryIn.value = s.summary;
        storyFields.push({ heading: headingIn, summary: summaryIn });
        appendAll(area,
          el('p', { class: 'edit-story-title' }, 'Story ' + (i + 1)),
          el('label', { for: 'edit-heading-' + d.id + '-' + i }, 'Heading'),
          headingIn,
          el('label', { for: 'edit-summary-' + d.id + '-' + i }, 'Summary'),
          summaryIn
        );
      });

      appendAll(area,errorEl, el('div', { class: 'actions' },
        el('button', {
          type: 'button',
          class: 'btn',
          onclick: function () {
            errorEl.hidden = true;
            var subject = subjectIn.value.trim();
            var intro = introIn.value.trim();
            if (!subject) { fail('Add a subject.'); return; }
            if (!intro) { fail('Add an intro.'); return; }
            var stories = [];
            for (var i = 0; i < storyFields.length; i++) {
              var heading = storyFields[i].heading.value.trim();
              var summary = storyFields[i].summary.value.trim();
              if (!heading || !summary) { fail('Each story needs a heading and a summary.'); return; }
              stories.push({ heading: heading, summary: summary });
            }
            editing[d.id] = false;
            setDecision(d.id, {
              edits: {
                subject: subject,
                preheader: preheaderIn.value.trim(),
                intro: intro,
                stories: stories
              },
              edits_at: new Date().toISOString()
            });
          }
        }, 'Save changes'),
        el('button', {
          type: 'button',
          class: 'btn secondary',
          onclick: function () {
            editing[d.id] = false;
            render();
          }
        }, 'Cancel')
      ));
    }

    function addSendBox() {
      if (!sendingOpen[d.id]) return;
      var box = el('div', { class: 'send-box' },
        el('p', { class: 'send-title' }, 'Send this preview by email')
      );

      if (sending[d.id]) {
        box.append(el('p', { class: 'send-status' },
          el('span', { class: 'spinner', 'aria-hidden': 'true' }),
          'Sending the preview. This takes a few seconds.'
        ));
        appendAll(area, box);
        return;
      }

      if (sendResults[d.id]) {
        box.append(el('p', { class: 'send-success', role: 'status' }, sendResults[d.id]));
      }

      var toIn = el('textarea', { id: 'send-to-' + d.id, placeholder: 'name@example.com, another@example.com' });
      toIn.value = sendDrafts[d.id] || '';
      toIn.addEventListener('input', function () { sendDrafts[d.id] = toIn.value; });
      appendAll(box,
        el('label', { for: 'send-to-' + d.id }, 'Email addresses'),
        toIn,
        el('p', { class: 'hint' }, 'Separate addresses with commas or new lines. Each address gets its own copy. Up to 20 addresses. Demo use only.')
      );
      if (sendErrors[d.id]) box.append(el('p', { class: 'error' }, sendErrors[d.id]));

      if (localApi) {
        if (localEmailReady) {
          appendAll(box,
            el('div', { class: 'actions' },
              el('button', {
                type: 'button',
                class: 'btn',
                onclick: function () { sendPreview(d, toIn.value); }
              }, 'Send email')
            ),
            el('p', { class: 'hint' }, 'The email uses this draft, including your saved edits.')
          );
        } else {
          appendAll(box, el('p', { class: 'error' },
            apiMode === 'remote'
              ? 'The backend cannot send email yet. Add BREVO_API_KEY and EMAIL_FROM in Vercel, then redeploy.'
              : 'No email key found. Add BREVO_API_KEY and EMAIL_FROM to .env and restart server.py.'));
        }
      } else {
        var copyBtn = el('button', {
          type: 'button',
          class: 'btn outline',
          onclick: function () {
            var payload = 'Draft ID: ' + d.id + '\nRecipients: ' + (toIn.value.trim() || '[add email addresses]');
            var done = function () { copyBtn.textContent = 'Copied'; };
            var failed = function () { copyBtn.textContent = 'Copy failed. Select the fields above.'; };
            if (navigator.clipboard && navigator.clipboard.writeText) {
              navigator.clipboard.writeText(payload).then(done, failed);
            } else {
              failed();
            }
          }
        }, 'Copy draft ID and addresses');
        appendAll(box,
          el('p', { class: 'hint' },
            'To send from this page, sign in above with your account. Or run the workflow on GitHub: Actions \u2192 Send newsletter preview \u2192 Run workflow. Paste the draft ID and addresses. The email uses the saved draft on GitHub.'),
          el('div', { class: 'actions' }, copyBtn)
        );
      }
      appendAll(area, box);
    }

    function addReviseBox() {
      if (!d.notes) return;
      var box = el('div', { class: 'revise-box' },
        el('p', { class: 'revise-title' }, 'Revision requested from the agent'),
        el('p', { class: 'revise-notes' }, '\u201c' + d.notes + '\u201d')
      );

      if (revising[d.id]) {
        appendAll(box,el('p', { class: 'revise-status' },
          el('span', { class: 'spinner', 'aria-hidden': 'true' }),
          'The agent is reading your notes and the source articles. This takes about 10-20 seconds.'
        ));
        appendAll(area,box);
        return;
      }

      if (localServer) {
        if (localAiReady) {
          appendAll(box,
            el('div', { class: 'actions' },
              el('button', {
                type: 'button',
                class: 'btn',
                onclick: function () { askAgent(d); }
              }, 'Let the agent revise now')
            ),
            el('p', { class: 'hint' }, 'The agent reads your notes and the source articles, then updates this draft.')
          );
        } else {
          appendAll(box,el('p', { class: 'error' },
            'No model key found. Add GROQ_API_KEY or OPENROUTER_API_KEY to .env and restart server.py.'));
        }
        if (revErrors[d.id]) appendAll(box,el('p', { class: 'error' }, 'Revision failed: ' + revErrors[d.id]));
      } else {
        var copyBtn = el('button', {
          type: 'button',
          class: 'btn outline',
          onclick: function () {
            var payload = 'Draft ID: ' + d.id + '\nNotes: ' + d.notes;
            var done = function () { copyBtn.textContent = 'Copied'; };
            var failed = function () { copyBtn.textContent = 'Copy failed. Select the notes above.'; };
            if (navigator.clipboard && navigator.clipboard.writeText) {
              navigator.clipboard.writeText(payload).then(done, failed);
            } else {
              failed();
            }
          }
        }, 'Copy draft ID and notes');
        appendAll(box,
          el('p', { class: 'hint' },
            'The public site cannot call the model. Run the workflow on GitHub: Actions \u2192 Revise newsletter draft \u2192 Run workflow. Paste the draft ID and your notes. The agent commits the revised draft, and this page shows it.'),
          el('div', { class: 'actions' }, copyBtn)
        );
      }
      appendAll(area,box);
    }

    if (d.status === 'pending' || d.status === 'rejected') {
      addPreviewRow(true);
      if (editing[d.id]) {
        addEditForm();
        return area;
      }
      var notes = el('textarea', { id: 'notes-' + d.id, placeholder: 'Tell the agent what to change, for example: make the intro shorter and add the publish date' });
      notes.value = d.notes || '';
      appendAll(area,
        el('label', { for: 'notes-' + d.id }, 'Reviewer notes'),
        notes,
        errorEl,
        el('div', { class: 'actions' },
          el('button', {
            type: 'button',
            class: 'btn',
            onclick: function () {
              editing[d.id] = false;
              setDecision(d.id, { status: 'approved', notes: notes.value });
            }
          }, 'Approve'),
          el('button', {
            type: 'button',
            class: 'btn secondary',
            onclick: function () {
              errorEl.hidden = true;
              if (!notes.value.trim()) { fail('Add notes so the agent knows what to change.'); return; }
              setDecision(d.id, { status: 'rejected', notes: notes.value.trim() });
            }
          }, 'Request revisions')
        )
      );
      if (d.status === 'rejected') addReviseBox();
    } else if (d.status === 'approved') {
      addPreviewRow(false);
      var when = el('input', { type: 'datetime-local', id: 'when-' + d.id, required: true });
      var whenTo = el('input', { type: 'text', id: 'when-to-' + d.id, required: true, placeholder: 'name@example.com, another@example.com' });
      whenTo.value = Array.isArray(d.recipients) ? d.recipients.join(', ') : '';
      appendAll(area,
        el('label', { for: 'when-' + d.id }, 'Send date and time (your local time)'),
        when,
        el('label', { for: 'when-to-' + d.id }, 'Send to email addresses'),
        whenTo,
        el('p', { class: 'hint' }, 'Separate addresses with commas. Up to 20 addresses. The sender checks for due drafts every 5 minutes and sends the email with the saved edits and story order.'),
        errorEl,
        d.notes ? el('p', { class: 'meta' }, 'Notes: ' + d.notes) : null
      );
      if (!localApi) {
        appendAll(area, el('p', { class: 'error' }, 'Sign in above to schedule a real send.'));
        return area;
      }
      area.append(el('div', { class: 'actions' },
        el('button', {
          type: 'button',
          class: 'btn',
          onclick: function () {
            errorEl.hidden = true;
            if (!when.value) { fail('Choose a date and time.'); return; }
            var date = new Date(when.value);
            if (isNaN(date.getTime())) { fail('Choose a valid date and time.'); return; }
            if (date.getTime() <= Date.now()) { fail('Choose a future time.'); return; }
            var to = whenTo.value.trim();
            if (!to) { fail('Add at least one email address for the scheduled send.'); return; }
            setDecision(d.id, { status: 'scheduled', scheduled: date.toISOString(), recipients: to });
          }
        }, 'Schedule')
      ));
    } else if (d.status === 'scheduled') {
      addPreviewRow(false);
      var toList = Array.isArray(d.recipients) ? d.recipients.join(', ') : '';
      appendAll(area,
        el('p', null, 'Scheduled for ' + formatDate(d.scheduled) + ' (your local time).'),
        el('p', { class: 'meta' }, 'UTC: ' + d.scheduled),
        el('p', { class: 'meta' }, 'Will send to: ' + (toList || 'No recipients set.')),
        el('p', { class: 'hint' }, 'The scheduled sender checks every 5 minutes. This card changes to Sent after the email goes out.'),
        d.notes ? el('p', { class: 'meta' }, 'Notes: ' + d.notes) : null,
        el('div', { class: 'actions' },
          el('button', {
            type: 'button',
            class: 'btn secondary',
            onclick: function () { setDecision(d.id, { status: 'approved', scheduled: null }); }
          }, 'Cancel schedule')
        )
      );
    } else if (d.status === 'send_failed') {
      addPreviewRow(false);
      var failedTo = Array.isArray(d.recipients) ? d.recipients.join(', ') : '';
      appendAll(area,
        el('p', { class: 'error' }, 'The scheduled send failed: ' + (d.send_error || 'Unknown error') + ' No email was sent for a failed first attempt; check the run history if some addresses were reached.'),
        el('p', null, 'Was scheduled for ' + formatDate(d.scheduled) + ' (your local time).'),
        failedTo ? el('p', { class: 'meta' }, 'Recipients: ' + failedTo) : null,
        d.notes ? el('p', { class: 'meta' }, 'Notes: ' + d.notes) : null,
        el('div', { class: 'actions' },
          el('button', {
            type: 'button',
            class: 'btn',
            onclick: function () { setDecision(d.id, { status: 'scheduled' }); }
          }, 'Retry scheduled send'),
          el('button', {
            type: 'button',
            class: 'btn secondary',
            onclick: function () { setDecision(d.id, { status: 'approved', scheduled: null }); }
          }, 'Cancel schedule')
        )
      );
    } else if (d.status === 'sent') {
      addPreviewRow(false);
      var sentTo = Array.isArray(d.recipients) && d.recipients.length ? d.recipients.join(', ') : '';
      appendAll(area,
        el('p', null, 'Sent ' + (d.sent_at ? formatDate(d.sent_at) : '') + ' to ' + (d.sent_count || 0) + ((d.sent_count || 0) === 1 ? ' address' : ' addresses') + '.'),
        sentTo ? el('p', { class: 'meta' }, 'Recipients from the schedule: ' + sentTo) : null,
        d.sent_at ? el('p', { class: 'meta' }, 'UTC: ' + d.sent_at) : null,
        d.notes ? el('p', { class: 'meta' }, 'Notes: ' + d.notes) : null
      );
    } else if (d.status === 'ready_for_delivery') {
      addPreviewRow(false);
      appendAll(area,
        el('p', null, 'Scheduled time reached. Sign in to the desk API to send scheduled drafts.'),
        d.notes ? el('p', { class: 'meta' }, 'Notes: ' + d.notes) : null
      );
    } else {
      appendAll(area,el('p', { class: 'hint' }, 'Unknown draft status: ' + d.status));
    }

    addSendBox();
    return area;
  }

  function sendPreview(d, raw) {
    var to = String(raw || '').trim();
    if (!to) {
      sendErrors[d.id] = 'Add at least one email address.';
      render();
      return;
    }
    delete sendErrors[d.id];
    delete sendResults[d.id];
    sending[d.id] = true;
    render();
    deskPost('send', { draft_id: d.id, to: to }).then(function (res) {
      return res.json().catch(function () { return { ok: false, error: 'HTTP ' + res.status }; });
    }).then(function (js) {
      if (!js || !js.ok) throw new Error((js && js.error) || 'Unknown error');
      sending[d.id] = false;
      var list = Array.isArray(js.sent_to) ? js.sent_to.join(', ') : '';
      sendResults[d.id] = 'Sent to ' + js.count + (js.count === 1 ? ' address' : ' addresses') + (list ? ': ' + list : '') + '.';
      sendDrafts[d.id] = '';
      render();
    }).catch(function (err) {
      sending[d.id] = false;
      sendErrors[d.id] = err.message || String(err);
      render();
    });
  }

  function askAgent(d) {
    revising[d.id] = true;
    delete revErrors[d.id];
    render();
    fetch('api/revise', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ draft_id: d.id, notes: d.notes })
    }).then(function (res) {
      return res.json().catch(function () { return { ok: false, error: 'HTTP ' + res.status }; });
    }).then(function (js) {
      if (!js || !js.ok) throw new Error((js && js.error) || 'Unknown error');
      return loadData();
    }).then(function () {
      revising[d.id] = false;
      render();
    }).catch(function (err) {
      revising[d.id] = false;
      revErrors[d.id] = err.message || String(err);
      render();
    });
  }

  function renderSection(listEl, countEl, drafts, emptyText, selectable) {
    listEl.replaceChildren();
    countEl.textContent = drafts.length + (drafts.length === 1 ? ' draft' : ' drafts');
    if (!drafts.length) {
      listEl.append(el('p', { class: 'empty-state' }, emptyText));
      return;
    }
    drafts.forEach(function (d) {
      listEl.append(renderCard(d, selectable));
    });
  }

  function scheduledRank(d) {
    if (d.status === 'scheduled') return 0;
    if (d.status === 'send_failed') return 1;
    if (d.status === 'approved') return 2;
    if (d.status === 'sent') return 3;
    if (d.status === 'ready_for_delivery') return 4;
    return 5;
  }

  var RUN_LABELS = {
    success: 'Draft published',
    no_new_posts: 'No new posts',
    failed: 'Run failed',
    revised: 'Draft revised',
    sent: 'Email sent',
    send_failed: 'Scheduled send failed',
    compiled: 'Combined draft built',
    compile_failed: 'Combine failed'
  };

  var RUN_CLASSES = {
    success: 'run-ok',
    no_new_posts: 'run-idle',
    failed: 'run-bad',
    revised: 'run-ok',
    sent: 'run-ok',
    send_failed: 'run-bad',
    compiled: 'run-ok',
    compile_failed: 'run-bad'
  };

  function renderAgent() {
    var s = remoteStatus || {};
    var work = s.work && typeof s.work === 'object' ? s.work : {};
    var status = s.status || 'never';
    var steps = [
      {
        title: 'Find new posts',
        detail: work.checked !== null && work.checked !== undefined
          ? work.checked + ' official posts checked'
          : 'Scans the AssetWorks blog'
      },
      {
        title: 'Skip seen posts',
        detail: work.skipped !== null && work.skipped !== undefined
          ? work.skipped + ' skipped, ' + (work.unseen !== null && work.unseen !== undefined ? work.unseen : '?') + ' new'
          : 'Skips posts already featured'
      },
      {
        title: 'Write the draft',
        detail: work.stories
          ? work.stories + (work.stories === 1 ? ' story drafted' : ' stories drafted')
          : 'Free models only, fail closed'
      },
      {
        title: 'Human review',
        detail: 'You edit, approve, or request changes'
      },
      {
        title: 'Schedule & hold',
        detail: 'No email is sent without approval'
      }
    ];

    pipelineEl.replaceChildren();
    steps.forEach(function (step, index) {
      var active = index < 3 && status !== 'never';
      pipelineEl.append(el('li', { class: 'step' + (active ? ' step-active' : '') },
        el('span', { class: 'step-num', 'aria-hidden': 'true' }, String(index + 1)),
        el('span', { class: 'step-text' },
          el('span', { class: 'step-title' }, step.title),
          el('span', { class: 'step-detail' }, step.detail)
        )
      ));
    });

    agentMetaEl.replaceChildren();
    if (status === 'never') {
      agentMetaEl.append(el('p', { class: 'hint' }, 'No agent run has happened yet. The next run will fill in these numbers.'));
      return;
    }

    var facts = [];
    if (s.model) facts.push(['Model', s.model]);
    if (s.mode) facts.push(['Mode', s.mode]);
    if (work.events !== null && work.events !== undefined) {
      facts.push(['Events', work.events + (work.events === 1 ? ' event' : ' events')]);
    }
    if (work.spotlight) facts.push(['Spotlight', work.spotlight]);
    if (work.tool_calls !== null && work.tool_calls !== undefined) {
      var calls = work.tool_calls + ' tool calls';
      if (work.model_calls !== null && work.model_calls !== undefined) calls += ' \u00b7 ' + work.model_calls + ' model calls';
      facts.push(['Agent steps', calls]);
    }
    if (work.tokens !== null && work.tokens !== undefined) facts.push(['Tokens used', String(work.tokens)]);
    if (work.fallback_used === true) facts.push(['Route', 'Primary failed; free fallback answered']);
    else if (work.fallback_used === false) facts.push(['Route', 'Primary model answered']);
    if (s.last_revision && s.last_revision.at) {
      facts.push(['Last revision', formatDate(s.last_revision.at) + (s.last_revision.model ? ' \u00b7 ' + s.last_revision.model : '')]);
    }
    facts.forEach(function (fact) {
      agentMetaEl.append(el('p', { class: 'fact' },
        el('span', { class: 'fact-label' }, fact[0]),
        el('span', { class: 'fact-value' }, fact[1])
      ));
    });
  }

  function historyItems(s) {
    if (Array.isArray(s.history) && s.history.length) return s.history;
    if (s.last_run && s.status && s.status !== 'never') {
      return [{
        run_at: s.last_run,
        status: s.status,
        subject: s.subject || '',
        stories: s.stories || 0,
        model: s.model || '',
        checked: null,
        skipped: null,
        tokens: null
      }];
    }
    return [];
  }

  function renderHistory() {
    var s = remoteStatus || {};
    var items = historyItems(s);
    historyListEl.replaceChildren();
    historyCountEl.textContent = items.length
      ? 'Last ' + items.length + (items.length === 1 ? ' run' : ' runs')
      : '';
    if (!items.length) {
      historyListEl.append(el('li', { class: 'history-empty' }, 'No runs recorded yet.'));
      return;
    }

    items.forEach(function (h) {
      var meta = [];
      if (h.stories) meta.push(h.stories + (h.stories === 1 ? ' story' : ' stories'));
      if (h.events) meta.push(h.events + (h.events === 1 ? ' event' : ' events'));
      if (h.spotlight) meta.push('Spotlight: ' + h.spotlight);
      if (h.recipients) meta.push(h.recipients + (h.recipients === 1 ? ' recipient' : ' recipients'));
      if (h.archive_fallback) meta.push('archive picks');
      if (h.checked !== null && h.checked !== undefined) meta.push(h.checked + ' posts checked');
      if (h.skipped) meta.push(h.skipped + ' skipped');
      if (h.tokens) meta.push(h.tokens + ' tokens');
      if (h.model) meta.push(h.model);
      historyListEl.append(el('li', { class: 'history-item' },
        el('div', { class: 'history-top' },
          el('span', { class: 'run-badge ' + (RUN_CLASSES[h.status] || 'run-idle') }, RUN_LABELS[h.status] || h.status),
          el('span', { class: 'history-time' }, formatDate(h.run_at || h.last_run || ''))
        ),
        h.subject ? el('p', { class: 'history-subject' }, h.subject) : null,
        meta.length ? el('p', { class: 'history-meta' }, meta.join(' \u00b7 ')) : null
      ));
    });
  }

  function buildEmail(d) {
    var inbox = el('div', { class: 'inbox-card' },
      el('p', { class: 'inbox-line' },
        el('span', { class: 'inbox-label' }, 'From'),
        ' AssetWorks Facilities <newsletter@goassetworks.com>'
      ),
      el('p', { class: 'inbox-line' },
        el('span', { class: 'inbox-label' }, 'Subject'),
        ' ',
        el('span', { class: 'inbox-subject' }, d.subject || '(no subject)')
      ),
      d.preheader ? el('p', { class: 'inbox-preheader' },
        el('span', { class: 'inbox-label' }, 'Preview'), d.preheader) : null
    );

    var frame = el('div', { class: 'email-frame' },
      el('div', { class: 'email-brand' },
        el('span', { class: 'email-brand-mark' }, 'AssetWorks'),
        ' ',
        el('span', { class: 'email-brand-sub' }, 'Facilities')
      ),
      el('p', { class: 'email-eyebrow' }, 'Campus insights \u00b7 Higher education facilities'),
      el('h2', { class: 'email-subject' }, d.subject || 'Untitled draft'),
      d.intro ? el('p', { class: 'email-intro' }, d.intro) : null
    );

    d.stories.forEach(function (s) {
      if (!s || typeof s !== 'object') return;
      var block = el('div', { class: 'email-story' },
        el('h3', null, s.heading || ''),
        el('p', null, s.summary || '')
      );
      if (isValidBlogUrl(s.url)) {
        block.append(el('a', { class: 'email-cta', href: s.url, target: '_blank', rel: 'noopener' },
          (s.cta || 'Read the full article') + ' \u2192'));
      }
      frame.append(block);
    });

    if (d.events.length) {
      var eventsBlock = el('div', { class: 'email-extra email-events' },
        el('h3', null, 'Upcoming events')
      );
      d.events.forEach(function (e) {
        var item = el('div', { class: 'email-event' },
          el('h4', null, e.title),
          el('p', { class: 'email-event-meta' }, [e.date, e.location].filter(Boolean).join(' \u00b7 ')),
          e.description ? el('p', null, e.description) : null
        );
        if (isValidHttpUrl(e.url)) {
          item.append(el('a', { class: 'email-link', href: e.url, target: '_blank', rel: 'noopener' }, 'Event details \u2192'));
        }
        eventsBlock.append(item);
      });
      eventsBlock.append(el('p', { class: 'email-event-more' },
        el('a', { class: 'email-link', href: d.events_url, target: '_blank', rel: 'noopener' }, 'View the events calendar \u2192')));
      frame.append(eventsBlock);
    }

    if (d.spotlight) {
      var spot = d.spotlight;
      var spotBlock = el('div', { class: 'email-extra email-spotlight' },
        el('p', { class: 'email-eyebrow' }, 'Product spotlight'),
        el('h3', null, spot.heading),
        spot.summary ? el('p', null, spot.summary) : null
      );
      if (isValidHttpUrl(spot.url)) {
        spotBlock.append(el('a', { class: 'email-cta', href: spot.url, target: '_blank', rel: 'noopener' },
          (spot.cta || 'Explore the product') + ' \u2192'));
      }
      frame.append(spotBlock);
    }

    if (d.contact) {
      var c = d.contact;
      var contactBlock = el('div', { class: 'email-cta-block' },
        el('p', { class: 'email-eyebrow' }, 'Get in touch'),
        el('h3', null, c.heading),
        c.summary ? el('p', { class: 'email-cta-text' }, c.summary) : null,
        el('p', { class: 'email-cta-row' },
          el('a', { class: 'email-cta', href: c.url, target: '_blank', rel: 'noopener' }, c.button + ' \u2192'))
      );
      var contactInfo = el('div', { class: 'email-contact-info' });
      if (c.address) contactInfo.append(el('p', null, el('strong', null, 'Office: '), c.address));
      if (c.phone) contactInfo.append(el('p', null, el('strong', null, 'Phone: '),
        el('a', { href: 'tel:' + c.phone_href }, c.phone)));
      if (c.sales_email) contactInfo.append(el('p', null, el('strong', null, 'Sales: '),
        el('a', { href: 'mailto:' + c.sales_email }, c.sales_email)));
      if (c.support_email) contactInfo.append(el('p', null, el('strong', null, 'Support: '),
        el('a', { href: 'mailto:' + c.support_email }, c.support_email)));
      if (contactInfo.childNodes.length) contactBlock.append(contactInfo);
      frame.append(contactBlock);
    }

    frame.append(el('div', { class: 'email-footer' },
      el('p', null, 'Draft for marketing review. Not approved for distribution.'),
      el('p', null, 'AssetWorks Facilities \u00b7 Demo preview. No email is sent.')
    ));

    return el('div', { class: 'email-wrap' },
      inbox,
      el('div', { class: 'email-canvas' }, frame)
    );
  }

  function openEmail(d) {
    emailPreviewEl.replaceChildren(buildEmail(d));
    lastFocus = document.activeElement;
    emailModalEl.hidden = false;
    document.body.classList.add('modal-open');
    emailCloseEl.focus();
  }

  function closeEmail() {
    if (emailModalEl.hidden) return;
    emailModalEl.hidden = true;
    document.body.classList.remove('modal-open');
    if (lastFocus && lastFocus.focus) lastFocus.focus();
  }

  function render() {
    var drafts = allDrafts();
    var review = drafts.filter(function (d) {
      return d.status === 'pending' || d.status === 'rejected';
    });
    var scheduled = drafts.filter(function (d) {
      return d.status === 'approved' || d.status === 'scheduled' || d.status === 'send_failed' || d.status === 'sent' || d.status === 'ready_for_delivery';
    });
    scheduled.sort(function (a, b) {
      var rank = scheduledRank(a) - scheduledRank(b);
      if (rank !== 0) return rank;
      if (a.status === 'scheduled' && b.status === 'scheduled') {
        return String(a.scheduled || '').localeCompare(String(b.scheduled || ''));
      }
      if (a.status === 'sent' && b.status === 'sent') {
        return String(b.sent_at || '').localeCompare(String(a.sent_at || ''));
      }
      return String(b.created_at).localeCompare(String(a.created_at));
    });

    statReviewEl.textContent = String(review.length);
    statScheduledEl.textContent = String(scheduled.length);
    renderSync();
    renderRunAgent();
    renderStatus();
    renderAgent();
    renderHistory();
    renderCompileTray();
    renderSection(reviewListEl, reviewCountEl, review,
      'No drafts are waiting for review. New agent drafts will appear here.', true);
    renderSection(scheduledListEl, scheduledCountEl, scheduled,
      'No approved or scheduled drafts yet. Approve a draft to move it here.', false);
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
        reason: typeof s.reason === 'string' ? s.reason.slice(0, 400) : '',
        cta: typeof s.cta === 'string' ? s.cta.slice(0, 80) : '',
        url: s.url,
        source_title: typeof s.source_title === 'string' ? s.source_title.slice(0, 180) : '',
        published: typeof s.published === 'string' ? s.published.slice(0, 10) : ''
      };
    });

    return {
      subject: String(d.subject).slice(0, 180),
      preheader: typeof d.preheader === 'string' ? d.preheader.slice(0, 300) : '',
      intro: String(d.intro).slice(0, 1600),
      stories: cleaned
    };
  }

  if (importFormEl && importJsonEl && importErrorEl) {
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
  }

  function runStamp(status, drafts) {
    var s = status && typeof status === 'object' ? status : {};
    var work = s.work && typeof s.work === 'object' ? s.work : {};
    var top = drafts && drafts[0] && drafts[0].id ? drafts[0].id : '';
    return String(s.last_run || '') + '|' + String(work.draft_id || '') + '|' + top;
  }

  function waitForAgentRun(before) {
    var tries = 0;
    window.clearInterval(runPollTimer);
    runPollTimer = window.setInterval(function () {
      tries += 1;
      Promise.all([
        loadJson(DATA_URL).catch(function () { return null; }),
        loadJson(STATUS_URL).catch(function () { return null; })
      ]).then(function (results) {
        var dataDoc = results[0];
        var status = results[1];
        var drafts = dataDoc && Array.isArray(dataDoc.drafts) ? dataDoc.drafts : [];
        if (runStamp(status, drafts) !== before) {
          window.clearInterval(runPollTimer);
          runPollTimer = null;
          return loadData().then(function () {
            var failed = remoteStatus && remoteStatus.status === 'failed';
            runningAgent = false;
            runAgentMsg = failed
              ? 'The agent run failed on GitHub. No new draft was created. See the run history.'
              : 'Agent run complete. A new draft was published.';
            runAgentTone = failed ? 'error' : 'ok';
            render();
          });
        }
        if (tries >= 36) {
          window.clearInterval(runPollTimer);
          runPollTimer = null;
          runningAgent = false;
          runAgentMsg = 'The agent run is still going on GitHub. Refresh the page in a minute to see the new draft.';
          runAgentTone = 'hint';
          render();
        }
      });
    }, 5000);
  }

  if (runAgentBtnEl) {
    runAgentBtnEl.addEventListener('click', function () {
      if (runningAgent) return;
      runAgentMsg = '';
      runAgentTone = '';
      if (!localApi) {
        if (runAgentLinkEl) runAgentLinkEl.hidden = false;
        runAgentMsg = 'Sign in above to run the agent here, or open the workflow page on GitHub.';
        runAgentTone = 'hint';
        renderRunAgent();
        return;
      }
      if (apiMode === 'remote') {
        if (!apiRunReady) {
          runAgentMsg = 'The backend has no GitHub token. Add GITHUB_TOKEN in Vercel and redeploy.';
          runAgentTone = 'error';
          renderRunAgent();
          return;
        }
        var before = runStamp(remoteStatus, remoteDrafts);
        runningAgent = true;
        renderRunAgent();
        deskPost('run', {}).then(function (res) {
          return res.json().catch(function () { return { ok: false, error: 'HTTP ' + res.status }; });
        }).then(function (js) {
          if (!js || !js.ok) throw new Error((js && js.error) || 'Unknown error');
          runAgentMsg = js.message || 'Agent run started on GitHub.';
          runAgentTone = 'hint';
          renderRunAgent();
          waitForAgentRun(before);
        }).catch(function (err) {
          runningAgent = false;
          runAgentMsg = err.message || String(err);
          runAgentTone = 'error';
          render();
        });
        return;
      }
      if (!localAiReady) {
        runAgentMsg = 'No model key found. Add GROQ_API_KEY or OPENROUTER_API_KEY to .env and restart server.py.';
        runAgentTone = 'error';
        renderRunAgent();
        return;
      }
      runningAgent = true;
      renderRunAgent();
      deskPost('run', {}).then(function (res) {
        return res.json().catch(function () { return { ok: false, error: 'HTTP ' + res.status }; });
      }).then(function (js) {
        if (!js || !js.ok) throw new Error((js && js.error) || 'Unknown error');
        return loadData().then(function () {
          runningAgent = false;
          runAgentMsg = js.message || 'Agent run complete.';
          runAgentTone = 'ok';
          render();
        });
      }).catch(function (err) {
        runningAgent = false;
        runAgentMsg = err.message || String(err);
        runAgentTone = 'error';
        render();
      });
    });
  }

  resetBtnEl.addEventListener('click', function () {
    localDecisions = {};
    if (!localApi) decisions = {};
    imports = [];
    editing = {};
    revising = {};
    revErrors = {};
    sendingOpen = {};
    sending = {};
    sendErrors = {};
    sendResults = {};
    sendDrafts = {};
    picks = { stories: {}, spotlight: {}, events: {}, notes: '' };
    compileMsg = '';
    compileTone = '';
    save(DECISIONS_KEY, localDecisions);
    save(IMPORTS_KEY, imports);
    savePicks();
    if (localApi) loadDesk();
    else render();
  });

  emailCloseEl.addEventListener('click', closeEmail);
  emailModalEl.addEventListener('click', function (event) {
    if (event.target && event.target.getAttribute('data-close') === 'true') closeEmail();
  });
  document.addEventListener('keydown', function (event) {
    if (event.key === 'Escape' && !emailModalEl.hidden) closeEmail();
  });

  function tick() {
    if (localApi) return;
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

  function loadDesk() {
    if (localApi) {
      return deskPost('state', {}).then(function (res) {
        return res.json().catch(function () { return { ok: false, error: 'HTTP ' + res.status }; });
      }).then(function (js) {
        if (!js || !js.ok) throw new Error((js && js.error) || 'Could not load the shared desk state.');
        decisions = normalizeDecisions(js.decisions);
        render();
      }).catch(function (err) {
        syncMsg = 'Could not load the shared desk state: ' + (err.message || String(err));
        syncTone = 'error';
        render();
      });
    }
    return loadJson('data/desk.json').catch(function () { return null; }).then(function (doc) {
      if (localApi) return;
      var shared = doc && doc.decisions ? normalizeDecisions(doc.decisions) : {};
      decisions = Object.assign({}, shared, normalizeDecisions(localDecisions));
      render();
    });
  }

  function refreshShared() {
    if (!localApi || document.hidden) return;
    if (runningAgent || compiling) return;
    if (Object.keys(editing).some(function (k) { return editing[k]; })) return;
    if (Object.keys(sendingOpen).some(function (k) { return sendingOpen[k]; })) return;
    if (Object.keys(revising).some(function (k) { return revising[k]; })) return;
    deskPost('state', {}).then(function (res) {
      return res.json().catch(function () { return null; });
    }).then(function (js) {
      if (!js || !js.ok || !js.decisions) return;
      var next = normalizeDecisions(js.decisions);
      if (JSON.stringify(next) !== JSON.stringify(decisions)) {
        decisions = next;
        render();
      }
    }).catch(function () {});
  }

  function loadData() {
    return Promise.all([
      loadJson(DATA_URL).catch(function () { return null; }),
      loadJson(STATUS_URL).catch(function () { return null; })
    ]).then(function (results) {
      var dataDoc = results[0];
      remoteStatus = results[1];
      remoteDrafts = dataDoc && Array.isArray(dataDoc.drafts) ? dataDoc.drafts : [];
      render();
      return loadDesk();
    });
  }

  function init() {
    if (!decisions || typeof decisions !== 'object' || Array.isArray(decisions)) decisions = {};
    if (!Array.isArray(imports)) imports = [];
    if (!apiConfig || typeof apiConfig !== 'object') apiConfig = { apiUrl: '', token: '', username: '' };
    if (!apiConfig.token) apiConfig = { apiUrl: apiConfig.apiUrl || '', token: '', username: apiConfig.username || '' };
    if (apiUrlEl) apiUrlEl.value = apiConfig.apiUrl || DEFAULT_API_URL;
    if (apiUrlEl) {
      apiUrlEl.addEventListener('change', function () { probeDemoLogin(apiUrlEl.value); });
      probeDemoLogin(apiUrlEl.value);
    }
    if (apiUrlChangeEl && apiUrlFieldEl) {
      apiUrlChangeEl.addEventListener('click', function () {
        apiUrlFieldEl.hidden = false;
        apiUrlChangeEl.parentNode.hidden = true;
        if (apiUrlEl) apiUrlEl.focus();
      });
    }
    if (apiDemoFillEl) {
      apiDemoFillEl.addEventListener('click', function () {
        if (!demoLogin) return;
        if (apiUsernameEl) apiUsernameEl.value = demoUser;
        if (apiPasswordEl) apiPasswordEl.value = demoPass;
        if (apiSaveEl) apiSaveEl.focus();
      });
    }
    if (apiUsernameEl) apiUsernameEl.value = apiConfig.username || '';
    if (apiPasswordEl) apiPasswordEl.value = '';
    normalizePicks();
    if (compileNotesEl) compileNotesEl.value = picks.notes;
    autoConnecting = !!(apiConfig.apiUrl && apiConfig.token);
    render();
    renderConnect();

    loadData();

    fetch('api/health', { cache: 'no-store' }).then(function (res) {
      if (!res.ok) throw new Error('No local API');
      return res.json();
    }).then(function (js) {
      if (js && js.ok && js.mode === 'local') {
        autoConnecting = false;
        localServer = true;
        apiMode = 'local';
        localApi = true;
        localAiReady = !!js.ai_ready;
        localEmailReady = !!js.email_ready;
        apiRunReady = localAiReady;
        render();
        renderConnect();
        loadDesk();
      }
    }).catch(function () {
      /* No local server. Resume a saved signed-in session, or show the sign-in panel. */
      if (apiConfig.apiUrl && apiConfig.token) {
        apiConnectMsg = 'Checking your session...';
        apiConnectTone = 'hint';
        renderConnect();
        resumeRemote(apiConfig.apiUrl, apiConfig.token).catch(function (err) {
          apiConfig.token = '';
          save(API_CONFIG_KEY, apiConfig);
          apiConnectMsg = err.message || 'Sign in again.';
          apiConnectTone = 'error';
        }).then(function () {
          autoConnecting = false;
          renderConnect();
        });
      } else {
        autoConnecting = false;
        renderConnect();
      }
    });

    if (apiChangeEl) {
      apiChangeEl.addEventListener('click', function () {
        connectOpen = true;
        if (apiUrlEl) apiUrlEl.value = apiConfig.apiUrl || apiUrlEl.value || DEFAULT_API_URL;
        probeDemoLogin(apiUrlEl ? apiUrlEl.value : '');
        if (apiUsernameEl) apiUsernameEl.value = apiConfig.username || apiUsernameEl.value;
        if (apiPasswordEl) apiPasswordEl.value = '';
        renderConnect();
        if (apiUsernameEl) apiUsernameEl.focus();
      });
    }

    if (apiSignoutEl) {
      apiSignoutEl.addEventListener('click', function () {
        signOutRemote('Signed out.');
      });
    }

    if (apiHideEl) {
      apiHideEl.addEventListener('click', function () {
        connectOpen = false;
        renderConnect();
      });
    }

    if (compileBuildEl) compileBuildEl.addEventListener('click', buildCombined);
    if (compileClearEl) compileClearEl.addEventListener('click', clearPicks);
    if (compileNotesEl) {
      compileNotesEl.addEventListener('input', function () {
        normalizePicks();
        picks.notes = compileNotesEl.value;
        savePicks();
      });
    }

    if (apiSaveEl) {
      apiSaveEl.addEventListener('click', function () {
        var url = apiUrlEl ? trimUrl(apiUrlEl.value) : '';
        var username = apiUsernameEl ? apiUsernameEl.value.trim() : '';
        var password = apiPasswordEl ? apiPasswordEl.value : '';
        if (!url) { apiConnectMsg = 'Add the desk API URL.'; apiConnectTone = 'error'; renderConnect(); return; }
        if (!validApiUrl(url)) { apiConnectMsg = 'Use the https URL of your Vercel project, for example https://your-project.vercel.app'; apiConnectTone = 'error'; renderConnect(); return; }
        if (!username) { apiConnectMsg = 'Add your username.'; apiConnectTone = 'error'; renderConnect(); return; }
        if (!password) { apiConnectMsg = 'Add your password.'; apiConnectTone = 'error'; renderConnect(); return; }
        apiConnectMsg = 'Signing in...';
        apiConnectTone = 'hint';
        renderConnect();
        apiSaveEl.disabled = true;
        loginRemote(url, username, password).catch(function (err) {
          apiConnectMsg = err.message || String(err);
          apiConnectTone = 'error';
        }).then(function () {
          apiSaveEl.disabled = false;
          if (apiPasswordEl) apiPasswordEl.value = '';
          renderConnect();
        });
      });
    }

    window.setInterval(tick, 5000);
    window.setInterval(refreshShared, 15000);
  }

  init();
})();
