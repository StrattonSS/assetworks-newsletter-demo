(function () {
  'use strict';

  var DATA_URL = 'data/drafts.json';
  var STATUS_URL = 'data/status.json';
  var CLICKS_URL = 'data/clicks.json';
  var DECISIONS_KEY = 'aw-editorial-decisions-v1';
  var IMPORTS_KEY = 'aw-editorial-imports-v2';
  var API_CONFIG_KEY = 'aw-editorial-api-v1';
  var DEFAULT_API_URL = 'https://assetworks-newsletter-demo.vercel.app';
  var PICKS_KEY = 'aw-editorial-picks-v1';
  var STEERING_KEY = 'aw-editorial-steering-v1';

  var STATUS_LABELS = {
    pending: 'Pending review',
    approved: 'Approved',
    rejected: 'Revisions requested',
    scheduled: 'Scheduled',
    send_failed: 'Send failed',
    sent: 'Sent',
    ready_for_delivery: 'Ready for delivery',
    discarded: 'Discarded'
  };

  var remoteDrafts = [];
  var remoteStatus = null;
  var remoteClicks = {};
  var subscribers = [];
  var discardingApproved = false;
  var subscriberMsg = '';
  var subscriberMsgTone = '';
  var localDecisions = load(DECISIONS_KEY, {});
  var decisions = localDecisions;
  var syncMsg = '';
  var syncTone = '';
  var imports = load(IMPORTS_KEY, []);
  var editing = {};
  var revising = {};
  var revErrors = {};
  var sendMode = {};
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
  var connectOpen = false;
  var mobileConnectOpen = false;
  var autoConnecting = false;
  var runPollTimer = null;
  var runningAgent = false;
  var runAgentMsg = '';
  var runAgentTone = '';
  var runProgress = null;
  var runProgressTimer = null;
  var picks = load(PICKS_KEY, { stories: {}, spotlight: {}, events: {}, notes: '' });
  var compiling = false;
  var compileMsg = '';
  var compileTone = '';
  var compilePollTimer = null;
  var dragState = null;
  var requiredApprovals = 1;
  var steeringNote = load(STEERING_KEY, '');
  if (typeof steeringNote !== 'string') steeringNote = '';
  var revPollTimer = null;

  var statusBarEl = document.getElementById('status-bar');
  var emailModalEl = document.getElementById('email-modal');
  var emailPreviewEl = document.getElementById('email-preview');
  var emailCloseEl = document.getElementById('email-close');
  var draftModalEl = document.getElementById('draft-modal');
  var draftModalBodyEl = document.getElementById('draft-modal-body');
  var draftCloseEl = document.getElementById('draft-close');
  var draftTarget = null;
  var draftLastFocus = null;
  var editModalEl = document.getElementById('edit-modal');
  var editModalBodyEl = document.getElementById('edit-modal-body');
  var editCloseEl = document.getElementById('edit-close');
  var editLastFocus = null;
  var editTarget = null;
  var scheduleModalEl = document.getElementById('schedule-modal');
  var scheduleModalBodyEl = document.getElementById('schedule-modal-body');
  var scheduleCloseEl = document.getElementById('schedule-close');
  var scheduleTarget = null;
  var scheduleLastFocus = null;
  var scheduleAfterPreview = null;
  var discardModalEl = document.getElementById('discard-modal');
  var discardCloseEl = document.getElementById('discard-close');
  var discardCancelEl = document.getElementById('discard-cancel');
  var discardConfirmEl = document.getElementById('discard-confirm');
  var discardGoodEl = document.getElementById('discard-good');
  var discardBadEl = document.getElementById('discard-bad');
  var discardNoteEl = document.getElementById('discard-note');
  var discardErrorEl = document.getElementById('discard-error');
  var discardCopyEl = document.getElementById('discard-copy');
  var discardTarget = null;
  var discardRating = '';
  var helperModalEl = document.getElementById('helper-modal');
  var helperModalBodyEl = document.getElementById('helper-modal-body');
  var helperModalTitleEl = document.getElementById('helper-modal-title');
  var helperCloseEl = document.getElementById('helper-close');
  var helperLastFocus = null;
  var helperAgentBtnEl = document.getElementById('helper-agent-btn');
  var helperSourcesBtnEl = document.getElementById('helper-sources-btn');
  var helperSubsBtnEl = document.getElementById('helper-subs-btn');
  var mobileHelperBarEl = document.getElementById('mobile-helper-bar');
  var overviewEl = document.querySelector('.overview');
  var deskSideEl = document.querySelector('.desk-side');
  var statStatusEl = document.querySelector('.overview .stat-status');
  var subscriberPanelEl = document.getElementById('subscriber-panel');
  var runAgentMobileBtnEl = document.getElementById('run-agent-mobile');
  var runAgentMobileMsgEl = document.getElementById('run-agent-mobile-msg');
  var lastFocus = null;
  var reviewListEl = document.getElementById('review-list');
  var scheduledListEl = document.getElementById('scheduled-list');
  var sentListEl = document.getElementById('sent-list');
  var discardedSectionEl = document.getElementById('discarded');
  var discardedListEl = document.getElementById('discarded-list');
  var discardedCountEl = document.getElementById('discarded-count');
  var reviewCountEl = document.getElementById('review-count');
  var scheduledCountEl = document.getElementById('scheduled-count');
  var sentCountEl = document.getElementById('sent-count');
  var importFormEl = document.getElementById('import-form');
  var importJsonEl = document.getElementById('import-json');
  var importErrorEl = document.getElementById('import-error');
  var resetBtnEl = document.getElementById('reset-btn');
  var statReviewEl = document.getElementById('stat-review');
  var statScheduledEl = document.getElementById('stat-scheduled');
  var statSentEl = document.getElementById('stat-sent');
  var statsReady = false;
  var discardApprovedEl = document.getElementById('discard-approved');
  var failBannerEl = document.getElementById('fail-banner');
  var failTitleEl = document.getElementById('fail-title');
  var failListEl = document.getElementById('fail-list');
  var alertBannerEl = document.getElementById('alert-banner');
  var alertTitleEl = document.getElementById('alert-title');
  var alertListEl = document.getElementById('alert-list');
  var sourceHealthEl = document.getElementById('source-health');
  var sourceHealthListEl = document.getElementById('source-health-list');
  var steeringNoteEl = document.getElementById('steering-note');
  var runAgentBtnEl = document.getElementById('run-agent-btn');
  var runAgentMsgEl = document.getElementById('run-agent-msg');
  var runProgressEl = document.getElementById('run-progress');
  var runProgressTitleEl = document.getElementById('run-progress-title');
  var runProgressDetailEl = document.getElementById('run-progress-detail');
  var runProgressStepsEl = document.getElementById('run-progress-steps');
  var connectPanelEl = document.getElementById('connect-panel');
  var connectBackdropEl = document.getElementById('connect-backdrop');
  var connectCloseEl = document.getElementById('connect-close');
  var connectAccountEl = document.getElementById('connect-account');
  var connectAccountUserEl = document.getElementById('connect-account-user');
  var connectSignoutEl = document.getElementById('connect-signout');
  var mobileSigninEl = document.getElementById('mobile-signin');
  var apiUrlFieldEl = document.getElementById('api-url-field');
  var apiUrlEl = document.getElementById('api-url');
  var apiUsernameEl = document.getElementById('api-username');
  var apiPasswordEl = document.getElementById('api-password');
  var apiSaveEl = document.getElementById('api-save');
  var apiHideEl = document.getElementById('api-hide');
  var apiChangeEl = document.getElementById('api-change');
  var apiSignoutEl = document.getElementById('api-signout');
  var connectUserEl = document.getElementById('connect-user');
  var connectNoteEl = document.getElementById('connect-note');
  var apiMsgEl = document.getElementById('api-msg');
  var compileTrayEl = document.getElementById('compile-tray');
  var compileSummaryEl = document.getElementById('compile-summary');
  var compileNotesEl = document.getElementById('compile-notes');
  var compileBuildEl = document.getElementById('compile-build');
  var compileClearEl = document.getElementById('compile-clear');
  var compileMsgEl = document.getElementById('compile-msg');
  var syncNoteEl = document.getElementById('sync-note');
  var clickReportEl = document.getElementById('click-report');
  var clickReportListEl = document.getElementById('click-report-list');
  var subscriberEmailEl = document.getElementById('subscriber-email');
  var subscriberAddEl = document.getElementById('subscriber-add');
  var subscriberCsvEl = document.getElementById('subscriber-csv');
  var subscriberImportEl = document.getElementById('subscriber-import');
  var subscriberCountEl = document.getElementById('subscriber-count');
  var subscriberRemoveEmailEl = document.getElementById('subscriber-remove-email');
  var subscriberRemoveBtnEl = document.getElementById('subscriber-remove');
  var subscriberMsgEl = document.getElementById('subscriber-msg');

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
    var mobile = isMobileView();
    var showPanel = mobileConnectOpen && !autoConnecting && !localServer;
    connectPanelEl.hidden = !showPanel;
    connectPanelEl.classList.toggle('mobile-open', mobile && showPanel);
    if (connectBackdropEl) connectBackdropEl.hidden = !showPanel;
    if (mobileSigninEl) {
      var showMobileSignin = !localServer && !autoConnecting;
      mobileSigninEl.hidden = !showMobileSignin;
      mobileSigninEl.textContent = connectedRemote ? 'Account' : 'Sign in';
      mobileSigninEl.setAttribute('aria-label', connectedRemote ? 'Account' : 'Sign in');
    }
    if (connectNoteEl) connectNoteEl.hidden = true;
    if (connectUserEl) connectUserEl.textContent = apiConfig.username ? 'Signed in as ' + apiConfig.username + '.' : '';
    if (apiHideEl) apiHideEl.hidden = true;
    var connectFieldsEl = connectPanelEl.querySelector('.connect-fields');
    if (connectFieldsEl) connectFieldsEl.hidden = connectedRemote;
    if (connectAccountEl) connectAccountEl.hidden = !connectedRemote;
    if (connectAccountUserEl) connectAccountUserEl.textContent = apiConfig.username || '';
    if (!apiMsgEl) return;
    apiMsgEl.textContent = apiConnectMsg;
    apiMsgEl.className = 'run-msg' + (apiConnectTone ? ' ' + apiConnectTone : '');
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
    requiredApprovals = Number(caps.required_approvals) > 0 ? Number(caps.required_approvals) : 1;
    apiConnectMsg = '';
    apiConnectTone = '';
    connectOpen = false;
    mobileConnectOpen = false;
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
    mobileConnectOpen = false;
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

  function isValidStoryUrl(value) {
    if (typeof value !== 'string') return false;
    var u;
    try {
      u = new URL(value);
    } catch (err) {
      return false;
    }
    if (u.protocol !== 'https:') return false;
    if (u.hostname === 'www.goassetworks.com') {
      return u.pathname === '/blog' || u.pathname.indexOf('/blog/') === 0 ||
        (u.pathname.indexOf('/hubfs/') === 0 && /\.pdf$/i.test(u.pathname));
    }
    if (u.hostname === 'fac.goassetworks.com') {
      return u.pathname.indexOf('/assetworld') === 0 || u.pathname.indexOf('/ace') === 0;
    }
    if (u.hostname === 'www.youtube.com') {
      return u.pathname === '/watch' && /^[A-Za-z0-9_-]{6,}$/.test(u.searchParams.get('v') || '');
    }
    return false;
  }

  function storyLinkLabel(url) {
    if (typeof url !== 'string') return 'Read the full article';
    if (url.indexOf('youtube.com/watch') >= 0) return 'Watch the video';
    if (/\.pdf(?:$|[?#])/i.test(url)) return 'Open the PDF';
    if (url.indexOf('fac.goassetworks.com/assetworld') >= 0) return 'View session details';
    if (url.indexOf('fac.goassetworks.com/ace') >= 0) return 'View training details';
    return 'Read the full article';
  }

  function formatDate(iso) {
    var date = new Date(iso);
    if (isNaN(date.getTime())) return String(iso);
    return date.toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' });
  }

  var SEND_HOUR = 9;

  function scheduleDate(value) {
    var match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(value || '').trim());
    if (!match) return null;
    var date = new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3]), SEND_HOUR, 0, 0, 0);
    if (isNaN(date.getTime())) return null;
    return date;
  }

  function localDayValue(date) {
    var pad = function (n) { return (n < 10 ? '0' : '') + n; };
    return date.getFullYear() + '-' + pad(date.getMonth() + 1) + '-' + pad(date.getDate());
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
      source: text(s.source),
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
          run_source: d.run_source === 'manual' ? 'manual' : (d.run_source === 'scheduled' ? 'scheduled' : ''),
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
          sent_to: Array.isArray(decision.sent_to) ? decision.sent_to.filter(function (x) { return typeof x === 'string'; }) : [],
          sent_via: decision.sent_via === 'manual' ? 'manual' : (decision.sent_via === 'scheduled' ? 'scheduled' : ''),
          send_error: text(decision.send_error),
          revision: typeof d.revision === 'number' && d.revision > 0 ? d.revision : 0,
          revised_at: revisedAt,
          last_notes: revisedAfterRequest ? notes : text(d.last_notes),
          change_summary: text(d.change_summary),
          reordered: reordered,
          compiled_from: Array.isArray(d.compiled_from) ? d.compiled_from.filter(function (x) { return x && typeof x === 'object'; }) : [],
          edited: !!edits,
          edited_at: edits ? editsAt : '',
          approvals: Array.isArray(decision.approvals) ? decision.approvals.filter(function (a) { return a && typeof a === 'object'; }) : [],
          feedback: decision.feedback && typeof decision.feedback === 'object' ? decision.feedback : null,
          engagement: decision.engagement && typeof decision.engagement === 'object' ? decision.engagement : null,
          history: Array.isArray(decision.history) ? decision.history.filter(function (h) { return h && typeof h === 'object'; }) : [],
          checks: d.checks && typeof d.checks === 'object' ? d.checks : null,
          email_checks: d.email_checks && typeof d.email_checks === 'object' ? d.email_checks : null,
          clicks: remoteClicks[d.id] && typeof remoteClicks[d.id] === 'object' ? remoteClicks[d.id] : null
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
    if (!localApi) {
      syncMsg = 'Sign in above with your desk account to review, edit, approve, or schedule drafts.';
      syncTone = 'error';
      render();
      return Promise.resolve(false);
    }
    var hadBefore = Object.prototype.hasOwnProperty.call(decisions, id);
    var before = hadBefore ? Object.assign({}, decisions[id]) : null;
    decisions[id] = Object.assign({}, decisions[id] || {}, { at: new Date().toISOString() }, patch);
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

  function focusDraftToggle(id) {
    var card = document.getElementById('card-' + id);
    if (!card) return;
    var section = card.closest('.board-section, #click-report, #source-health, #subscriber-panel');
    if (section && section.classList.contains('mobile-collapsed') && isMobileView()) {
      setSectionCollapsed(section, false);
      equalizeCards();
    }
    var toggle = card.querySelector('.card-toggle');
    if (toggle && toggle.focus) toggle.focus();
  }

  function mobileCheckNote(message) {
    if (!isMobileView()) return null;
    return el('p', { class: 'mobile-check-note' }, message);
  }

  function restoreHelperPanels() {
    if (statStatusEl && overviewEl && statStatusEl.parentNode !== overviewEl) {
      overviewEl.insertBefore(statStatusEl, mobileHelperBarEl && mobileHelperBarEl.parentNode === overviewEl ? mobileHelperBarEl : null);
    }
    if (sourceHealthEl && deskSideEl && sourceHealthEl.parentNode !== deskSideEl) deskSideEl.append(sourceHealthEl);
    if (subscriberPanelEl && deskSideEl && subscriberPanelEl.parentNode !== deskSideEl) deskSideEl.append(subscriberPanelEl);
  }

  function openHelperModal(kind, trigger) {
    if (!helperModalEl || !helperModalBodyEl) return;
    if (!helperModalEl.hidden) closeHelperModal();
    restoreHelperPanels();
    helperModalBodyEl.replaceChildren();
    helperLastFocus = trigger || document.activeElement;
    var title = 'Details';
    if (kind === 'agent' && statStatusEl) {
      title = 'Agent status';
      helperModalBodyEl.append(statStatusEl);
    } else if (kind === 'sources') {
      title = 'Source health';
      if (sourceHealthEl && !sourceHealthEl.hidden) {
        if (sourceHealthEl.classList.contains('mobile-collapsed')) setSectionCollapsed(sourceHealthEl, false);
        helperModalBodyEl.append(sourceHealthEl);
      } else {
        helperModalBodyEl.append(el('p', { class: 'hint' }, 'No source health data is available yet.'));
      }
    } else if (kind === 'subs' && subscriberPanelEl) {
      title = 'Subscribers';
      if (subscriberPanelEl.classList.contains('mobile-collapsed')) setSectionCollapsed(subscriberPanelEl, false);
      helperModalBodyEl.append(subscriberPanelEl);
    }
    if (helperModalTitleEl) helperModalTitleEl.textContent = title;
    helperModalEl.hidden = false;
    document.body.classList.add('modal-open');
    if (helperCloseEl) helperCloseEl.focus();
  }

  function closeHelperModal() {
    if (!helperModalEl || helperModalEl.hidden) return;
    helperModalEl.hidden = true;
    restoreHelperPanels();
    if (helperModalBodyEl) helperModalBodyEl.replaceChildren();
    if (emailModalEl.hidden && (!draftModalEl || draftModalEl.hidden) && (!editModalEl || editModalEl.hidden) && (!scheduleModalEl || scheduleModalEl.hidden) && (!discardModalEl || discardModalEl.hidden)) {
      document.body.classList.remove('modal-open');
    }
    if (helperLastFocus && helperLastFocus.focus) helperLastFocus.focus();
  }

  function updateDiscardRating() {
    if (discardGoodEl) discardGoodEl.className = 'btn btn-small' + (discardRating === 'up' ? '' : ' secondary');
    if (discardBadEl) discardBadEl.className = 'btn btn-small' + (discardRating === 'down' ? '' : ' secondary');
  }

  function openDiscardModal(d) {
    discardTarget = d;
    discardRating = '';
    if (discardCopyEl) discardCopyEl.textContent = 'Discard this draft? It moves to Discarded drafts and is not sent. Any scheduled send is cancelled. You can restore it later.';
    if (discardNoteEl) discardNoteEl.value = '';
    if (discardErrorEl) { discardErrorEl.textContent = ''; discardErrorEl.hidden = true; }
    updateDiscardRating();
    lastFocus = document.activeElement;
    discardModalEl.hidden = false;
    document.body.classList.add('modal-open');
    if (discardGoodEl) discardGoodEl.focus();
  }

  function closeDiscardModal() {
    if (!discardModalEl || discardModalEl.hidden) return;
    discardModalEl.hidden = true;
    discardTarget = null;
    if (emailModalEl.hidden && (!editModalEl || editModalEl.hidden) && (!scheduleModalEl || scheduleModalEl.hidden) && (!draftModalEl || draftModalEl.hidden)) {
      document.body.classList.remove('modal-open');
    }
    if (lastFocus && lastFocus.focus) lastFocus.focus();
  }

  function discardDraftAsk(d) {
    openDiscardModal(d);
  }

  function permanentlyDeleteDraft(d) {
    if (!localApi || !d) return;
    if (!window.confirm('Permanently delete this discarded draft? This cannot be undone.')) return;
    if (draftModalEl && !draftModalEl.hidden) closeDraftModal();
    syncMsg = 'Permanently deleting...';
    syncTone = 'hint';
    render();
    deskPost('delete', { draft_id: d.id }).then(function (res) {
      return res.json().catch(function () { return { ok: false, error: 'HTTP ' + res.status }; });
    }).then(function (js) {
      if (!js || !js.ok) throw new Error((js && js.error) || 'Unknown error');
      remoteDrafts = (remoteDrafts || []).filter(function (x) { return !x || x.id !== d.id; });
      delete decisions[d.id];
      if (js.decisions && typeof js.decisions === 'object' && !Array.isArray(js.decisions)) {
        decisions = normalizeDecisions(js.decisions);
      }
      syncMsg = 'Discarded draft permanently deleted.';
      syncTone = 'ok';
      render();
      var nextToggle = discardedListEl ? discardedListEl.querySelector('.card-toggle') : null;
      if (!nextToggle) nextToggle = document.querySelector('.board-section .card-toggle');
      if (nextToggle && nextToggle.focus) nextToggle.focus();
    }).catch(function (err) {
      syncMsg = 'Could not permanently delete the draft: ' + (err.message || String(err));
      syncTone = 'error';
      render();
    });
  }

  function closeDraftModal() {
    if (!draftModalEl || draftModalEl.hidden) return;
    draftModalEl.hidden = true;
    draftTarget = null;
    if (emailModalEl.hidden && (!discardModalEl || discardModalEl.hidden) && (!editModalEl || editModalEl.hidden) && (!scheduleModalEl || scheduleModalEl.hidden)) {
      document.body.classList.remove('modal-open');
    }
    if (draftLastFocus && draftLastFocus.focus) draftLastFocus.focus();
  }

  function approveDraft(d) {
    var notesEl = document.getElementById('notes-' + d.id);
    var notesValue = notesEl ? notesEl.value : (d.notes || '');
    editing[d.id] = false;
    render();
    setDecision(d.id, { status: 'approved', notes: notesValue }).then(function (ok) {
      if (!ok) return;
      var updated = decisions[d.id] || {};
      var approvalsCount = Array.isArray(updated.approvals) ? updated.approvals.length : 0;
      if (updated.status === 'pending' && approvalsCount < requiredApprovals) {
        syncMsg = 'Approval recorded (' + approvalsCount + ' of ' + requiredApprovals + '). It needs another reviewer.';
        syncTone = 'hint';
        render();
        return;
      }
      render();
      var approvedDraft = allDrafts().filter(function (x) { return x.id === d.id; })[0] || d;
      var approvedCard = document.getElementById('card-' + d.id);
      var approvedToggle = approvedCard ? approvedCard.querySelector('.card-toggle') : null;
      scheduleAfterPreview = d.id;
      openEmail(approvedDraft, approvedToggle);
    });
  }

  function openDraftModal(d) {
    draftTarget = d;
    draftModalBodyEl.replaceChildren();
    var titleEl = document.getElementById('draft-modal-title');
    if (titleEl) titleEl.textContent = d.subject || 'Draft';

    var toolbarLeft = el('div', { class: 'draft-toolbar-left' });
    var toolbarRight = el('div', { class: 'draft-toolbar-right' });
    var toolbar = el('div', { class: 'draft-modal-toolbar' }, toolbarLeft, toolbarRight);

    if (localApi) {
      toolbarLeft.append(renderFeedbackBox(d));
      if (d.status === 'pending' || d.status === 'rejected') {
        var revError = el('p', { class: 'error', hidden: true });
        var notesIn = el('textarea', { id: 'notes-' + d.id, placeholder: 'Tell the agent what to change, for example: make the intro shorter and add the publish date' });
        notesIn.value = d.notes || '';
        var revActions = el('div', { class: 'actions' },
          el('button', {
            type: 'button',
            class: 'btn secondary',
            onclick: function () {
              revError.hidden = true;
              if (!notesIn.value.trim()) {
                revError.textContent = 'Add notes so the agent knows what to change.';
                revError.hidden = false;
                return;
              }
              var notes = notesIn.value.trim();
              closeDraftModal();
              setDecision(d.id, { status: 'rejected', notes: notes }).then(function (ok) {
                if (ok) focusDraftToggle(d.id);
              });
            }
          }, 'Request revisions')
        );
        if (d.edited) {
          revActions.append(el('button', {
            type: 'button',
            class: 'btn secondary',
            onclick: function () {
              closeDraftModal();
              setDecision(d.id, { edits: null, edits_at: null }).then(function (ok) {
                if (ok) focusDraftToggle(d.id);
              });
            }
          }, 'Undo edits'));
        }
        if (d.reordered) {
          revActions.append(el('button', {
            type: 'button',
            class: 'btn secondary',
            onclick: function () {
              closeDraftModal();
              setOrder(d.id, null).then(function (ok) {
                if (ok) focusDraftToggle(d.id);
              });
            }
          }, 'Reset order'));
        }
        toolbarLeft.append(el('div', { class: 'draft-revision-box' },
          el('label', { for: 'notes-' + d.id }, 'Request revisions from the agent'),
          notesIn,
          revError,
          revActions
        ));
        if (d.status === 'rejected') {
          var reviseNode = renderReviseBox(d);
          if (reviseNode) toolbarLeft.append(reviseNode);
        }
      }

      toolbarRight.append(el('button', {
        type: 'button',
        class: 'btn secondary',
        onclick: function () {
          var current = allDrafts().filter(function (x) { return x.id === d.id; })[0] || d;
          closeDraftModal();
          openEmail(current);
        }
      }, 'Preview email'));
      if (d.status === 'pending' || d.status === 'rejected') {
        var mineApproved = d.approvals.some(function (a) { return (a.by || '') === (apiConfig.username || ''); });
        var approveLabel = requiredApprovals <= 1 ? 'Approve' : (mineApproved ? 'Approved by you' : 'Approve (' + d.approvals.length + ' of ' + requiredApprovals + ')');
        toolbarRight.append(
          el('button', {
            type: 'button',
            class: 'btn',
            disabled: requiredApprovals > 1 && mineApproved,
            onclick: function () { closeDraftModal(); approveDraft(d); }
          }, approveLabel),
          el('button', {
            type: 'button',
            class: 'btn secondary',
            onclick: function () { closeDraftModal(); openEditModal(d); }
          }, 'Edit draft')
        );
      }
      if (['pending', 'rejected', 'approved', 'scheduled', 'send_failed', 'ready_for_delivery'].indexOf(d.status) !== -1) {
        toolbarRight.append(el('button', {
          type: 'button',
          class: 'btn secondary danger',
          onclick: function () { closeDraftModal(); discardDraftAsk(d); }
        }, 'Discard draft'));
      }
    } else {
      toolbarLeft.append(el('p', { class: 'hint signin-hint' }, 'Sign in above with your desk account to approve, edit, schedule, or send this draft. Anyone can preview the email without signing in.'));
    }

    var contentWrap = el('div', { class: 'draft-modal-content' });
    var desktopBtn = el('button', { type: 'button', class: 'btn btn-small', 'aria-pressed': 'true' }, 'Desktop');
    var mobileBtn = el('button', { type: 'button', class: 'btn btn-small secondary', 'aria-pressed': 'false' }, 'Mobile');
    function setView(mobile) {
      contentWrap.classList.toggle('mobile-preview', mobile);
      desktopBtn.className = 'btn btn-small' + (mobile ? ' secondary' : '');
      mobileBtn.className = 'btn btn-small' + (mobile ? '' : ' secondary');
      desktopBtn.setAttribute('aria-pressed', mobile ? 'false' : 'true');
      mobileBtn.setAttribute('aria-pressed', mobile ? 'true' : 'false');
    }
    desktopBtn.addEventListener('click', function () { setView(false); });
    mobileBtn.addEventListener('click', function () { setView(true); });
    var viewBar = el('div', { class: 'draft-view-bar' },
      el('span', { class: 'preview-view-label' }, 'Draft view'),
      el('div', { class: 'preview-view-buttons' }, desktopBtn, mobileBtn),
      mobileCheckNote('Check this draft on a desktop before sending.')
    );
    setView(isMobileView());

    appendAll(contentWrap,
      d.revision > 0 ? renderRevised(d) : null,
      d.preheader ? el('p', { class: 'card-preheader' },
        el('span', { class: 'field-label' }, 'Preview text: '), d.preheader) : null,
      d.intro ? el('p', { class: 'card-intro' }, d.intro) : null
    );
    if (d.stories.length) {
      var storyList = el('div', { class: 'story-list' });
      d.stories.forEach(function (s, i) { storyList.append(renderStory(s, i, d, false)); });
      contentWrap.append(storyList);
    }
    appendAll(contentWrap,
      renderEventsSection(d, false),
      renderSpotlightSection(d, false),
      renderContactSection(d),
      renderHistory(d),
      d.status !== 'pending' && d.status !== 'rejected' ? renderActions(d) : null
    );

    draftModalBodyEl.append(toolbar, viewBar, contentWrap);
    draftLastFocus = document.activeElement;
    draftModalEl.hidden = false;
    document.body.classList.add('modal-open');
    draftCloseEl.focus();
  }

  function closeEditModal(d) {
    if (!editModalEl || editModalEl.hidden) return;
    if (!d) d = editTarget;
    editModalEl.hidden = true;
    if (d) editing[d.id] = false;
    editTarget = null;
    if (emailModalEl.hidden && (!discardModalEl || discardModalEl.hidden) && (!scheduleModalEl || scheduleModalEl.hidden) && (!draftModalEl || draftModalEl.hidden)) {
      document.body.classList.remove('modal-open');
    }
    if (editLastFocus && editLastFocus.focus) editLastFocus.focus();
  }

  function closeScheduleModal() {
    if (!scheduleModalEl || scheduleModalEl.hidden) return;
    scheduleModalEl.hidden = true;
    scheduleTarget = null;
    if (emailModalEl.hidden && (!discardModalEl || discardModalEl.hidden) && (!editModalEl || editModalEl.hidden) && (!draftModalEl || draftModalEl.hidden)) {
      document.body.classList.remove('modal-open');
    }
    if (scheduleLastFocus && scheduleLastFocus.focus) scheduleLastFocus.focus();
  }

  function openSchedulePrompt(d) {
    scheduleTarget = d;
    var errorEl = el('p', { class: 'error', hidden: true });
    function fail(message) {
      errorEl.textContent = message;
      errorEl.hidden = false;
    }
    var when = el('input', { type: 'date', id: 'prompt-when-' + d.id, required: true, min: localDayValue(new Date()) });
    var toIn = el('input', { type: 'text', id: 'prompt-to-' + d.id, placeholder: 'name@example.com, another@example.com' });
    toIn.value = Array.isArray(d.recipients) ? d.recipients.join(', ') : '';
    function scheduleTo(raw) {
      errorEl.hidden = true;
      if (!when.value) { fail('Choose a send date.'); return; }
      var date = scheduleDate(when.value);
      if (!date) { fail('Choose a valid date.'); return; }
      if (date.getTime() <= Date.now()) { fail('Choose a date with 9:00 AM still ahead, or a later date.'); return; }
      if (!raw || (Array.isArray(raw) && !raw.length)) { fail('Add at least one email address for the scheduled send.'); return; }
      closeScheduleModal();
      setDecision(d.id, { status: 'scheduled', scheduled: date.toISOString(), recipients: raw }).then(function (ok) {
        if (ok) focusDraftToggle(d.id);
      });
    }
    scheduleModalBodyEl.replaceChildren(
      el('p', { class: 'schedule-draft-name' }, 'Approved draft: ' + (d.subject || 'Untitled draft')),
      el('label', { for: 'prompt-when-' + d.id }, 'Send date'),
      when,
      el('label', { for: 'prompt-to-' + d.id }, 'Email addresses'),
      el('div', { class: 'send-inline' },
        toIn,
        el('button', {
          type: 'button',
          class: 'btn secondary',
          onclick: function () {
            if (!subscribers.length) { fail('No subscribers yet. Add addresses in the Subscribers panel.'); return; }
            scheduleTo(subscribers.slice());
          }
        }, 'Send to subscribers')
      ),
      el('p', { class: 'hint' }, 'The email goes out at 9:00 AM your local time on the date you pick. Up to 200 addresses. The saved edits and story order are used.'),
      mobileCheckNote('Check this draft on a desktop before sending.'),
      errorEl,
      el('div', { class: 'actions' },
        el('button', {
          type: 'button',
          class: 'btn',
          onclick: function () { scheduleTo(toIn.value.trim()); }
        }, 'Schedule send'),
        el('button', {
          type: 'button',
          class: 'btn secondary',
          onclick: closeScheduleModal
        }, 'Schedule later')
      )
    );
    scheduleLastFocus = document.activeElement;
    scheduleModalEl.hidden = false;
    document.body.classList.add('modal-open');
    when.focus();
  }

  function openEditModal(d) {
    var errorEl = el('p', { class: 'error', hidden: true });
    function fail(message) {
      errorEl.textContent = message;
      errorEl.hidden = false;
    }
    var subjectIn = el('input', { type: 'text', id: 'edit-subject-' + d.id });
    subjectIn.value = d.subject || '';
    var preheaderIn = el('input', { type: 'text', id: 'edit-preheader-' + d.id });
    preheaderIn.value = d.preheader || '';
    var introIn = el('textarea', { id: 'edit-intro-' + d.id });
    introIn.value = d.intro || '';
    var storyFields = [];
    var storyBlocks = d.stories.map(function (s, i) {
      var headingIn = el('input', { type: 'text', id: 'edit-heading-' + d.id + '-' + i });
      headingIn.value = s.heading || '';
      var summaryIn = el('textarea', { id: 'edit-summary-' + d.id + '-' + i });
      summaryIn.value = s.summary || '';
      storyFields.push({ heading: headingIn, summary: summaryIn });
      return el('div', { class: 'edit-story-block' },
        el('p', { class: 'edit-story-title' }, 'Story ' + (i + 1)),
        el('div', { class: 'edit-story-grid' },
          el('div', { class: 'edit-field' },
            el('label', { for: 'edit-heading-' + d.id + '-' + i }, 'Heading'),
            headingIn
          ),
          el('div', { class: 'edit-field' },
            el('label', { for: 'edit-summary-' + d.id + '-' + i }, 'Summary'),
            summaryIn
          )
        )
      );
    });

    var mainCol = el('div', { class: 'edit-modal-main' },
      el('p', { class: 'edit-hint' }, 'Change the text, then save. Your edits are saved for the team and show up in the email preview and sends.'),
      el('div', { class: 'edit-field-grid' },
        el('div', { class: 'edit-field' },
          el('label', { for: 'edit-subject-' + d.id }, 'Subject'),
          subjectIn
        ),
        el('div', { class: 'edit-field' },
          el('label', { for: 'edit-preheader-' + d.id }, 'Preheader'),
          preheaderIn
        ),
        el('div', { class: 'edit-field edit-field-full' },
          el('label', { for: 'edit-intro-' + d.id }, 'Intro'),
          introIn
        )
      ),
      storyBlocks,
      errorEl,
      el('div', { class: 'actions' },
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
            closeEditModal(d);
            setDecision(d.id, {
              edits: {
                subject: subject,
                preheader: preheaderIn.value.trim(),
                intro: intro,
                stories: stories
              },
              edits_at: new Date().toISOString()
            }).then(function (ok) {
              if (ok) focusDraftToggle(d.id);
            });
          }
        }, 'Save changes'),
        el('button', {
          type: 'button',
          class: 'btn secondary',
          onclick: function () { closeEditModal(d); }
        }, 'Cancel')
      )
    );

    var sideErrorEl = el('p', { class: 'error', hidden: true });
    var notesIn = el('textarea', { id: 'edit-notes-' + d.id, placeholder: 'Tell the agent what to change, for example: make the intro shorter and add the publish date' });
    notesIn.value = d.notes || '';
    var sideCol = el('aside', { class: 'edit-modal-side' },
      el('h3', { class: 'edit-side-title' }, 'Request revisions from the agent'),
      el('p', { class: 'edit-side-hint' }, 'Write what the agent should change. It reads your notes and the source articles, then updates this draft.'),
      el('label', { for: 'edit-notes-' + d.id }, 'Reviewer notes'),
      notesIn,
      sideErrorEl,
      el('div', { class: 'actions' },
        el('button', {
          type: 'button',
          class: 'btn secondary',
          onclick: function () {
            sideErrorEl.hidden = true;
            if (!notesIn.value.trim()) {
              sideErrorEl.textContent = 'Add notes so the agent knows what to change.';
              sideErrorEl.hidden = false;
              return;
            }
            var notes = notesIn.value.trim();
            closeEditModal(d);
            setDecision(d.id, { status: 'rejected', notes: notes }).then(function (ok) {
              if (ok) focusDraftToggle(d.id);
            });
          }
        }, 'Request revisions')
      )
    );

    editModalBodyEl.replaceChildren(el('div', { class: 'edit-modal-grid' }, mainCol, sideCol));
    editTarget = d;
    editing[d.id] = true;
    editLastFocus = document.activeElement;
    editModalEl.hidden = false;
    document.body.classList.add('modal-open');
    subjectIn.focus();
  }

  function submitDiscardModal() {
    if (!discardTarget) return;
    var note = discardNoteEl ? discardNoteEl.value.trim() : '';
    if (note && !discardRating) {
      if (discardErrorEl) {
        discardErrorEl.textContent = 'Choose Good content or Bad content so the agent can use your note.';
        discardErrorEl.hidden = false;
      }
      return;
    }
    var target = discardTarget;
    var patch = { status: 'discarded' };
    if (discardRating) {
      patch.feedback = {
        rating: discardRating,
        note: note,
        by: apiConfig.username || 'local',
        at: new Date().toISOString()
      };
    }
    editing[target.id] = false;
    closeDiscardModal();
    setDecision(target.id, patch).then(function (ok) {
      if (ok) focusDraftToggle(target.id);
    });
  }

  function discardApprovedDrafts() {
    if (discardingApproved) return;
    var ids = allDrafts().filter(function (d) { return d.status === 'approved'; }).map(function (d) { return d.id; });
    if (!ids.length) return;
    if (!window.confirm('Discard all ' + ids.length + ' approved ' + (ids.length === 1 ? 'draft' : 'drafts') + '? They move to Discarded drafts and are not sent. You can restore them later.')) return;
    discardingApproved = true;
    syncMsg = 'Discarding ' + ids.length + ' approved ' + (ids.length === 1 ? 'draft...' : 'drafts...');
    syncTone = 'hint';
    render();
    var done = 0;
    var chain = Promise.resolve();
    ids.forEach(function (id) {
      chain = chain.then(function () {
        return setDecision(id, { status: 'discarded' }).then(function (ok) { if (ok) done += 1; });
      });
    });
    chain.then(function () {
      discardingApproved = false;
      syncMsg = 'Discarded ' + done + ' approved ' + (done === 1 ? 'draft.' : 'drafts.');
      syncTone = done ? 'ok' : 'error';
      render();
    });
  }

  function renderSync() {
    if (!syncNoteEl) return;
    var message = syncMsg;
    var tone = syncTone;
    syncNoteEl.hidden = !message;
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

  function canPickHighlights() {
    if (localApi) return true;
    compileMsg = 'Sign in above with your desk account to pick highlights and build a combined draft.';
    compileTone = 'error';
    render();
    return false;
  }

  function togglePickStory(draftId, url) {
    if (!canPickHighlights()) return;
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
    if (!canPickHighlights()) return;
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
    if (!canPickHighlights()) return;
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
    var visible = localApi && (hasPicks || compiling || !!compileMsg);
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
      compileMsg = 'No model key found. Add a free model key (GROQ_API_KEY, OPENROUTER_API_KEY, or GEMINI_API_KEY) to .env and restart server.py.';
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
    runAgentBtnEl.textContent = runningAgent ? 'Running agent...' : 'Run agent now';
    runAgentBtnEl.disabled = !!runningAgent;
    if (runAgentMobileBtnEl) {
      runAgentMobileBtnEl.hidden = !localApi;
      runAgentMobileBtnEl.textContent = runningAgent ? 'Running agent...' : 'Run agent now';
      runAgentMobileBtnEl.disabled = !!runningAgent;
    }
    var message = runningAgent
      ? (apiMode === 'remote'
          ? 'The agent is running on GitHub. This takes about 1 to 2 minutes.'
          : 'Reading official posts, events, and products. This takes about 30-60 seconds.')
      : runAgentMsg;
    var tone = runAgentTone;
    if (!localApi && !message) {
      message = 'Sign in above to run the agent manually.';
      tone = 'hint';
    }
    if (runAgentMsgEl) {
      runAgentMsgEl.textContent = message;
      runAgentMsgEl.className = 'run-msg' + (tone ? ' ' + tone : '');
    }
    if (runAgentMobileMsgEl) {
      runAgentMobileMsgEl.textContent = localApi ? message : '';
      runAgentMobileMsgEl.className = 'run-msg' + (localApi && tone ? ' ' + tone : '');
    }
    renderRunProgress();
  }

  function renderRunProgress() {
    if (!runProgressEl || !runProgressTitleEl || !runProgressStepsEl) return;
    var progress = runProgress;
    var steps = progress && Array.isArray(progress.steps) ? progress.steps : [];
    if (!progress || (!runningAgent && !steps.length && !progress.error && !progress.stage)) {
      runProgressEl.hidden = true;
      runProgressTitleEl.textContent = '';
      if (runProgressDetailEl) runProgressDetailEl.textContent = '';
      runProgressStepsEl.replaceChildren();
      return;
    }
    runProgressEl.hidden = false;
    runProgressTitleEl.textContent = progress.error || progress.stage || (runningAgent ? 'Agent run started' : 'Last agent run');
    if (runProgressDetailEl) {
      runProgressDetailEl.textContent = progress.error && progress.stage ? progress.stage : (progress.detail || '');
    }
    runProgressStepsEl.replaceChildren();
    steps.forEach(function (item) {
      if (!item || !item.label) return;
      var status = item.status === 'done' || item.status === 'failed' ? item.status : (item.status === 'running' ? 'running' : 'queued');
      var mark = status === 'done' ? '\u2713' : status === 'failed' ? '\u2717' : status === 'running' ? '\u2022' : '\u25cb';
      runProgressStepsEl.append(el('li', { class: 'run-step ' + status },
        el('span', { class: 'run-step-mark', 'aria-hidden': 'true' }, mark),
        el('span', { class: 'run-step-label' }, item.label),
        item.detail ? el('span', { class: 'run-step-detail' }, item.detail) : null
      ));
    });
  }

  function stopRunProgressPoll() {
    if (runProgressTimer) {
      window.clearInterval(runProgressTimer);
      runProgressTimer = null;
    }
  }

  function finishRunProgress(failed, message) {
    stopRunProgressPoll();
    if (runProgress) {
      (runProgress.steps || []).forEach(function (item) {
        if (item && (item.status === 'running' || item.status === 'queued')) {
          item.status = failed ? 'failed' : 'done';
        }
      });
      runProgress.stage = failed ? 'Agent run failed' : 'Agent run complete';
      if (failed && message) runProgress.error = message;
    }
    renderRunAgent();
  }

  function pollLocalProgress() {
    fetch('api/run-progress', { cache: 'no-store' }).then(function (res) {
      if (!res.ok) throw new Error('HTTP ' + res.status);
      return res.json();
    }).then(function (js) {
      if (!js || !js.ok || !js.progress) return;
      var doc = js.progress;
      var steps = Array.isArray(doc.steps) ? doc.steps.map(function (s) {
        return {
          label: String(s && s.label || ''),
          status: String(s && s.status || ''),
          detail: String(s && s.detail || '')
        };
      }) : [];
      runProgress = {
        stage: String(doc.stage || ''),
        detail: String(doc.detail || ''),
        error: String(doc.error || ''),
        steps: steps
      };
      renderRunAgent();
    }).catch(function () {});
  }

  function startLocalProgressPoll() {
    stopRunProgressPoll();
    pollLocalProgress();
    runProgressTimer = window.setInterval(pollLocalProgress, 2000);
  }

  function pollRemoteProgress() {
    deskPost('run_status', {}).then(function (res) {
      return res.json().catch(function () { return null; });
    }).then(function (js) {
      if (!js || !js.ok) return;
      var run = js.run && typeof js.run === 'object' ? js.run : {};
      var steps = Array.isArray(js.steps) ? js.steps.map(function (s) {
        return {
          label: String(s && s.label || ''),
          status: String(s && s.status || ''),
          detail: String(s && s.detail || '')
        };
      }).filter(function (s) { return s.label; }) : [];
      var stage;
      if (run.status === 'queued') stage = 'Waiting for GitHub to start the run';
      else if (run.status === 'in_progress') stage = run.stage ? ('Agent is working: ' + run.stage) : 'Agent is working on GitHub';
      else if (run.status === 'completed') {
        stage = run.conclusion === 'success' ? 'Agent run complete' : 'Agent run ended: ' + (run.conclusion || 'failed');
      } else {
        stage = js.message || 'Agent run started on GitHub';
      }
      runProgress = { stage: stage, detail: '', error: '', steps: steps, url: run.url || '' };
      renderRunAgent();
    }).catch(function () {});
  }

  function startRemoteProgressPoll() {
    stopRunProgressPoll();
    pollRemoteProgress();
    runProgressTimer = window.setInterval(pollRemoteProgress, 4000);
  }

  function renderStatus() {
    var s = remoteStatus || {};
    var message;
    var tone = 'idle';
    if (!s.last_run || !s.status || s.status === 'never') {
      message = 'No scheduled agent run yet.';
    } else if (s.status === 'skipped') {
      message = 'Last agent run: ' + formatDate(s.last_run) + '. Skipped: an automatic draft is already on the desk today.';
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
    if (localApi && d && d.stories && d.stories.length > 1) {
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
    if (s.source && s.source !== 'Blog') meta.append(el('span', { class: 'source-tag' }, s.source));
    if (s.published) {
      var ageText = '';
      var pubTime = Date.parse(String(s.published) + 'T12:00:00Z');
      if (!isNaN(pubTime)) {
        var daysOld = Math.floor((Date.now() - pubTime) / 86400000);
        if (daysOld >= 0) {
          ageText = daysOld === 0 ? ' (today)' : daysOld === 1 ? ' (1 day ago)' : ' (' + daysOld + ' days ago)';
        }
      }
      meta.append(el('span', null, 'Published ' + formatDay(s.published) + ageText));
    }
    if (isValidStoryUrl(s.url)) {
      meta.append(el('a', { href: s.url, target: '_blank', rel: 'noopener' }, storyLinkLabel(s.url) + ' \u2197'));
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

  function renderHistory(d) {
    if (!d.history || !d.history.length) return null;
    var list = el('ul', { class: 'history-list' });
    d.history.slice().reverse().forEach(function (h) {
      var detail = text(h.detail);
      if (/^\d{4}-\d{2}-\d{2}T/.test(detail)) detail = formatDate(detail);
      list.append(el('li', null,
        (h.at ? formatDate(h.at) : '') +
        ' \u00b7 ' + (h.by || 'reviewer') +
        ' \u00b7 ' + (h.action || 'Updated') +
        (detail ? ': ' + detail : '')
      ));
    });
    return el('details', { class: 'history-box' },
      el('summary', null, 'Edit history (' + d.history.length + ')'),
      list
    );
  }

  function draftBrief(d) {
    var parts = [];
    if (d.status === 'sent') parts.push('Sent to ' + (d.sent_count || 0) + ((d.sent_count || 0) === 1 ? ' address' : ' addresses'));
    if (d.stories.length) parts.push(d.stories.length + (d.stories.length === 1 ? ' story' : ' stories'));
    if (d.events.length) parts.push(d.events.length + (d.events.length === 1 ? ' event' : ' events'));
    if (d.spotlight) {
      var name = d.spotlight.product || d.spotlight.heading || '';
      parts.push(name ? 'Spotlight: ' + name : '1 spotlight');
    }
    return parts.join(' \u00b7 ');
  }

  function draftBriefDetail(d) {
    if (d.preheader) return d.preheader;
    if (d.stories.length) return d.stories.map(function (s) { return s.heading; }).join(' \u00b7 ');
    return d.intro || '';
  }

  function renderCard(d) {
    var card = el('article', { id: 'card-' + d.id, class: 'card' });

    var header = el('div', { class: 'card-top' },
      el('div', { class: 'card-tags' },
        el('span', { class: 'badge ' + d.status }, STATUS_LABELS[d.status] || d.status),
        d.run_source === 'manual'
          ? el('span', { class: 'tag manual-tag', title: 'Started by a person' }, 'Manual run')
          : null,
        d.run_source === 'scheduled'
          ? el('span', { class: 'tag auto-tag', title: 'Started by the scheduled run' }, 'Automatic run')
          : null,
        localApi && ['pending', 'rejected', 'approved', 'scheduled', 'send_failed', 'ready_for_delivery'].indexOf(d.status) !== -1
          ? el('button', {
              type: 'button',
              class: 'tag card-discard',
              title: 'Discard this draft',
              onclick: function (ev) {
                ev.stopPropagation();
                discardDraftAsk(d);
              }
            }, 'Discard')
          : null,
        d.status === 'sent'
          ? el('span', { class: 'tag ' + (d.sent_via === 'manual' ? 'manual-tag' : 'schedule-tag') }, d.sent_via === 'manual' ? 'Manual send' : 'Scheduled send')
          : null,
        d.status === 'scheduled' && localApi
          ? el('button', {
              type: 'button',
              class: 'tag schedule-cancel',
              title: 'Cancel this scheduled send',
              onclick: function (ev) {
                ev.stopPropagation();
                setDecision(d.id, { status: 'approved', scheduled: null });
              }
            }, 'Cancel send')
          : null,
        d.status === 'discarded' && localApi
          ? el('button', {
              type: 'button',
              class: 'tag card-restore',
              title: 'Restore this draft to review',
              onclick: function (ev) {
                ev.stopPropagation();
                setDecision(d.id, { status: 'pending' });
              }
            }, 'Restore to review')
          : null,
        d.status === 'discarded' && localApi
          ? el('button', {
              type: 'button',
              class: 'tag card-delete',
              title: 'Delete this draft permanently',
              onclick: function (ev) {
                ev.stopPropagation();
                permanentlyDeleteDraft(d);
              }
            }, 'Delete permanently')
          : null,
        d.edited ? el('span', { class: 'tag edit-tag' }, 'Edited by reviewer') : null,
        d.revision > 0 ? el('span', { class: 'tag rev-tag' }, 'Agent revision ' + d.revision) : null,
        d.compiled_from && d.compiled_from.length
          ? el('span', { class: 'tag' }, 'Combined from ' + d.compiled_from.length + (d.compiled_from.length === 1 ? ' draft' : ' drafts'))
          : null,
        d.reordered ? el('span', { class: 'tag' }, 'Reordered by reviewer') : null,
        d.approvals.length ? el('span', { class: 'tag' }, 'Approvals ' + d.approvals.length + ' of ' + requiredApprovals) : null,
        d.feedback ? el('span', { class: 'tag' }, 'Feedback: ' + (d.feedback.rating === 'up' ? 'Good pick' : 'Not useful')) : null
      ),
      el('div', { class: 'card-top-actions' },
        d.status === 'sent' && d.sent_at
          ? el('span', { class: 'card-date' }, 'Sent ' + formatDate(d.sent_at))
          : (d.status === 'scheduled' && d.scheduled
            ? el('span', { class: 'card-date' }, 'Scheduled to send ' + formatDate(d.scheduled))
            : (d.created_at ? el('span', { class: 'card-date' }, 'Created ' + formatDate(d.created_at)) : null)),
        el('button', {
          type: 'button',
          class: 'btn btn-small outline card-preview-btn',
          title: 'Preview the email for this draft',
          onclick: function (ev) {
            ev.stopPropagation();
            openEmail(d);
          }
        }, 'Preview email')
      )
    );

    var toggle = el('button', {
      type: 'button',
      class: 'card-toggle',
      'aria-expanded': 'false',
      onclick: function () { openDraftModal(d); }
    },
      el('span', { class: 'card-toggle-text' },
        el('span', { class: 'card-subject' }, d.subject || 'Untitled draft'),
        el('span', { class: 'card-brief' }, draftBrief(d)),
        el('span', { class: 'card-brief-detail' }, draftBriefDetail(d))
      ),
      el('span', { class: 'card-toggle-label' }, 'Open draft \u25be')
    );

    appendAll(card, header, toggle);
    return card;
  }

  function renderFeedbackBox(d) {
    var wrap = el('div', { class: 'feedback-box' });
    var noteIn = el('input', { type: 'text', id: 'feedback-note-' + d.id, placeholder: 'Optional note for the agent' });
    noteIn.value = d.feedback && typeof d.feedback.note === 'string' ? d.feedback.note : '';
    function send(rating) {
      setDecision(d.id, { feedback: { rating: rating, note: noteIn.value.trim(), by: apiConfig.username || 'local', at: new Date().toISOString() } });
    }
    var upActive = !!(d.feedback && d.feedback.rating === 'up');
    var downActive = !!(d.feedback && d.feedback.rating === 'down');
    var actions = el('div', { class: 'feedback-actions' },
      el('button', { type: 'button', class: 'btn btn-small' + (upActive ? '' : ' secondary'), onclick: function () { send('up'); } }, 'Good pick'),
      el('button', { type: 'button', class: 'btn btn-small' + (downActive ? '' : ' secondary'), onclick: function () { send('down'); } }, 'Not useful')
    );
    if (d.feedback) {
      actions.append(el('button', { type: 'button', class: 'btn btn-small secondary', onclick: function () { setDecision(d.id, { feedback: null }); } }, 'Clear feedback'));
    }
    var row = el('div', { class: 'feedback-row' },
      el('span', { class: 'feedback-label' }, 'Feedback for the agent'),
      noteIn,
      actions
    );
    wrap.append(row);
    if (d.feedback && d.feedback.note) {
      wrap.append(el('p', { class: 'feedback-note' }, 'Saved note: \u201c' + d.feedback.note + '\u201d' + (d.feedback.by ? ' \u2014 ' + d.feedback.by : '')));
    }
    return wrap;
  }

  function renderReviseBox(d) {
    if (!d.notes) return null;
    var box = el('div', { class: 'revise-box' },
      el('p', { class: 'revise-title' }, 'Revision requested from the agent'),
      el('p', { class: 'revise-notes' }, '\u201c' + d.notes + '\u201d')
    );

    if (revising[d.id]) {
      appendAll(box, el('p', { class: 'revise-status' },
        el('span', { class: 'spinner', 'aria-hidden': 'true' }),
        'The agent is reading your notes and the source articles. This takes about 10-20 seconds.'
      ));
      return box;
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
        appendAll(box, el('p', { class: 'error' },
          'No model key found. Add a free model key (GROQ_API_KEY, OPENROUTER_API_KEY, or GEMINI_API_KEY) to .env and restart server.py.'));
      }
      if (revErrors[d.id]) appendAll(box, el('p', { class: 'error' }, 'Revision failed: ' + revErrors[d.id]));
    } else if (localApi && apiMode === 'remote' && apiRunReady) {
      appendAll(box,
        el('div', { class: 'actions' },
          el('button', {
            type: 'button',
            class: 'btn',
            onclick: function () { askAgent(d); }
          }, 'Let the agent revise now')
        ),
        el('p', { class: 'hint' }, 'The agent reads your notes and the source items on GitHub, then updates this draft. This takes about 1 to 2 minutes.'),
        revErrors[d.id] ? el('p', { class: 'error' }, 'Revision failed: ' + revErrors[d.id]) : null
      );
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
          'Sign in above with your account to revise with one click. Or run the workflow on GitHub: Actions \u2192 Revise newsletter draft \u2192 Run workflow. Paste the draft ID and your notes. The agent commits the revised draft, and this page shows it.'),
        el('div', { class: 'actions' }, copyBtn)
      );
    }
    return box;
  }

  function renderActions(d) {
    var area = el('div', { class: 'card-actions' });
    if (!localApi) {
      appendAll(area,
        el('p', { class: 'hint signin-hint' }, 'Sign in above with your desk account to approve, edit, schedule, or send this draft. Anyone can preview the email without signing in.')
      );
      return area;
    }
    var errorEl = el('p', { class: 'error', hidden: true });

    function fail(message) {
      errorEl.textContent = message;
      errorEl.hidden = false;
    }

    function addSendBox() {
      if (sendMode[d.id] !== 'send') return;
      var box = el('div', { class: 'send-box' },
        el('p', { class: 'send-title' }, 'Send this email now')
      );

      if (sending[d.id]) {
        box.append(el('p', { class: 'send-status' },
          el('span', { class: 'spinner', 'aria-hidden': 'true' }),
          'Sending the email. This takes a few seconds.'
        ));
        appendAll(area, box);
        return;
      }

      var toIn = el('input', { type: 'text', id: 'send-to-' + d.id, placeholder: 'name@example.com, another@example.com' });
      toIn.value = sendDrafts[d.id] || '';
      toIn.addEventListener('input', function () { sendDrafts[d.id] = toIn.value; });
      if (sendErrors[d.id]) box.append(el('p', { class: 'error' }, sendErrors[d.id]));

      if (localApi) {
        if (localEmailReady) {
          appendAll(box,
            el('label', { for: 'send-to-' + d.id }, 'Email addresses'),
            el('div', { class: 'send-inline' },
              toIn,
              el('button', {
                type: 'button',
                class: 'btn secondary',
                onclick: function () {
                  if (!subscribers.length) { fail('No subscribers yet. Add addresses in the Subscribers panel.'); return; }
                  sendPreview(d, 'subscribers');
                }
              }, 'Send to subscribers')
            ),
            el('div', { class: 'actions' },
              el('button', {
                type: 'button',
                class: 'btn',
                onclick: function () { sendPreview(d, toIn.value); }
              }, 'Send now'),
              el('button', {
                type: 'button',
                class: 'btn secondary',
                onclick: function () { sendMode[d.id] = ''; render(); }
              }, 'Close')
            ),
            el('p', { class: 'hint' }, 'Write email addresses to send now, or leave the field empty and select Send to subscribers. Separate addresses with commas. Up to 200 addresses. The email uses this draft and your saved edits.')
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

    function addEngagementBox() {
      if (d.status !== 'sent') return;
      var clicks = d.clicks || {};
      var total = typeof clicks.clicks === 'number' ? clicks.clicks : 0;
      var opens = typeof clicks.opens === 'number' ? clicks.opens : 0;
      var peopleCount = clicks.people && typeof clicks.people === 'object' ? Object.keys(clicks.people).length : 0;
      var box = el('div', { class: 'engagement-box' },
        el('p', { class: 'engagement-title' }, 'Link clicks'));
      if (!total && !opens) {
        box.append(el('p', { class: 'engagement-saved' }, 'No link clicks or opens yet. Links in sent emails use the click counter.'));
      } else {
        box.append(el('p', { class: 'engagement-saved' },
          total + ' click' + (total === 1 ? '' : 's') + ' on links in this issue' +
          (opens ? ', ' + opens + ' open' + (opens === 1 ? '' : 's') : '') +
          (peopleCount ? ', ' + peopleCount + ' tracked ' + (peopleCount === 1 ? 'person' : 'people') : '')));
        var links = clicks.links && typeof clicks.links === 'object' ? Object.keys(clicks.links).map(function (url) {
          var item = clicks.links[url] || {};
          return {
            url: url,
            label: text(item.label) || url,
            count: typeof item.clicks === 'number' ? item.clicks : 0
          };
        }).sort(function (a, b) { return b.count - a.count; }) : [];
        if (links.length) {
          var list = el('ul', { class: 'click-list' });
          links.forEach(function (item) {
            list.append(el('li', null,
              el('span', { class: 'click-label' }, item.label),
              el('span', { class: 'click-count' }, String(item.count))));
          });
          box.append(list);
        }
      }
      area.append(box);
    }

    function approvalLine(prefix) {
      if (!d.approvals.length) return null;
      return el('p', { class: 'meta approvals-line' }, prefix + ': ' + d.approvals.map(function (a) {
        return (a.by || 'reviewer') + (a.at ? ' (' + formatDate(a.at) + ')' : '');
      }).join(', '));
    }

    if (d.status === 'approved') {
      var mode = sendMode[d.id] || '';
      appendAll(area,
        approvalLine('Approved by'),
        d.notes ? el('p', { class: 'meta' }, 'Notes: ' + d.notes) : null,
        errorEl,
        el('div', { class: 'actions' },
          el('button', {
            type: 'button',
            class: 'btn',
            onclick: function () { sendMode[d.id] = mode === 'send' ? '' : 'send'; render(); }
          }, mode === 'send' ? 'Close send' : 'Send'),
          el('button', {
            type: 'button',
            class: 'btn secondary',
            onclick: function () { sendMode[d.id] = mode === 'schedule' ? '' : 'schedule'; render(); }
          }, mode === 'schedule' ? 'Close schedule' : 'Schedule')
        )
      );
      if (mode === 'schedule') {
        var when = el('input', { type: 'date', id: 'when-' + d.id, required: true, min: localDayValue(new Date()) });
        var whenTo = el('input', { type: 'text', id: 'when-to-' + d.id, placeholder: 'name@example.com, another@example.com' });
        whenTo.value = Array.isArray(d.recipients) ? d.recipients.join(', ') : '';
        function scheduleTo(raw) {
          errorEl.hidden = true;
          if (!when.value) { fail('Choose a send date.'); return; }
          var date = scheduleDate(when.value);
          if (!date) { fail('Choose a valid date.'); return; }
          if (date.getTime() <= Date.now()) { fail('Choose a date with 9:00 AM still ahead, or a later date.'); return; }
          if (!raw || (Array.isArray(raw) && !raw.length)) { fail('Add at least one email address for the scheduled send.'); return; }
          setDecision(d.id, { status: 'scheduled', scheduled: date.toISOString(), recipients: raw });
        }
        area.append(el('div', { class: 'send-box' },
          el('p', { class: 'send-title' }, 'Schedule this email'),
          el('label', { for: 'when-' + d.id }, 'Send date'),
          when,
          el('label', { for: 'when-to-' + d.id }, 'Email addresses (optional)'),
          el('div', { class: 'send-inline' },
            whenTo,
            el('button', {
              type: 'button',
              class: 'btn secondary',
              onclick: function () {
                if (!subscribers.length) { fail('No subscribers yet. Add addresses in the Subscribers panel.'); return; }
                scheduleTo(subscribers.slice());
              }
            }, 'Send to subscribers')
          ),
          el('p', { class: 'hint' }, 'The email goes out at 9:00 AM your local time on the date you pick. Up to 200 addresses. The saved edits and story order are used.'),
          el('div', { class: 'actions' },
            el('button', {
              type: 'button',
              class: 'btn',
              onclick: function () { scheduleTo(whenTo.value.trim()); }
            }, 'Schedule'),
            el('button', {
              type: 'button',
              class: 'btn secondary',
              onclick: function () { sendMode[d.id] = ''; render(); }
            }, 'Close')
          )
        ));
      }
    } else if (d.status === 'scheduled') {
      var toList = Array.isArray(d.recipients) ? d.recipients.join(', ') : '';
      appendAll(area,
        el('p', { class: 'schedule-when' }, 'Scheduled to send ' + formatDate(d.scheduled) + ' (your local time, 9:00 AM on the chosen date).'),
        el('p', { class: 'meta' }, 'UTC: ' + d.scheduled),
        el('p', { class: 'meta' }, 'Will send to: ' + (toList || (localApi ? 'No recipients set.' : 'Hidden until you sign in.'))),
        el('p', { class: 'hint' }, 'The sender checks for due drafts every few minutes and starts soon after the due time. This card changes to Sent after the email goes out.'),
        approvalLine('Approved by'),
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
      var failedTo = Array.isArray(d.recipients) ? d.recipients.join(', ') : '';
      appendAll(area,
        el('p', { class: 'error' }, 'The scheduled send failed: ' + (d.send_error || 'Unknown error') + ' No email was sent for a failed first attempt; check the run history if some addresses were reached.'),
        el('p', null, 'Was scheduled for ' + formatDate(d.scheduled) + ' (your local time).'),
        failedTo ? el('p', { class: 'meta' }, 'Recipients: ' + failedTo) : null,
        approvalLine('Approved by'),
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
      var sentTo = d.sent_to.length ? d.sent_to.join(', ') : (Array.isArray(d.recipients) && d.recipients.length ? d.recipients.join(', ') : '');
      appendAll(area,
        sendResults[d.id] ? el('p', { class: 'send-success', role: 'status' }, sendResults[d.id]) : null,
        el('p', null, 'Sent ' + (d.sent_at ? formatDate(d.sent_at) : '') + ' (' + (d.sent_via === 'manual' ? 'manual send' : 'scheduled send') + ') to ' + (d.sent_count || 0) + ((d.sent_count || 0) === 1 ? ' address' : ' addresses') + '.'),
        sentTo ? el('p', { class: 'meta' }, 'Recipients: ' + sentTo) : null,
        d.sent_at ? el('p', { class: 'meta' }, 'UTC: ' + d.sent_at) : null,
        approvalLine('Approved by'),
        d.notes ? el('p', { class: 'meta' }, 'Notes: ' + d.notes) : null
      );
      addEngagementBox();
    } else if (d.status === 'ready_for_delivery') {
      appendAll(area,
        el('p', null, 'Scheduled time reached, but this card is not on the shared schedule. Cancel it to return it to approved, or discard it.'),
        d.scheduled ? el('p', { class: 'meta' }, 'Was scheduled for ' + formatDate(d.scheduled)) : null,
        d.notes ? el('p', { class: 'meta' }, 'Notes: ' + d.notes) : null,
        errorEl,
        el('div', { class: 'actions' },
          el('button', {
            type: 'button',
            class: 'btn secondary',
            onclick: function () { setDecision(d.id, { status: 'approved', scheduled: null }); }
          }, 'Cancel schedule')
        )
      );
    } else if (d.status === 'discarded') {
      appendAll(area,
        el('p', { class: 'meta' }, 'This draft is discarded. It is not approved and it is not sent. It is permanently deleted after 30 days in discarded.'),
        d.notes ? el('p', { class: 'meta' }, 'Notes: ' + d.notes) : null,
        errorEl,
        el('div', { class: 'actions' },
          el('button', {
            type: 'button',
            class: 'btn secondary',
            onclick: function () { setDecision(d.id, { status: 'pending' }); }
          }, 'Restore to review'),
          localApi ? el('button', {
            type: 'button',
            class: 'btn danger',
            onclick: function () { permanentlyDeleteDraft(d); }
          }, 'Delete permanently') : null
        )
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
      sendMode[d.id] = '';
      if (js.decisions && typeof js.decisions === 'object' && !Array.isArray(js.decisions)) decisions = normalizeDecisions(js.decisions);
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

  function waitForRevision(d, beforeRevisedAt, beforeRevAt) {
    var tries = 0;
    window.clearInterval(revPollTimer);
    revPollTimer = window.setInterval(function () {
      tries += 1;
      Promise.all([
        loadJson(DATA_URL).catch(function () { return null; }),
        loadJson(STATUS_URL).catch(function () { return null; })
      ]).then(function (results) {
        var dataDoc = results[0];
        var statusDoc = results[1];
        var drafts = dataDoc && Array.isArray(dataDoc.drafts) ? dataDoc.drafts : [];
        var found = null;
        drafts.forEach(function (x) { if (x && x.id === d.id) found = x; });
        var revisedAt = found ? String(found.revised_at || '') : '';
        var lastRev = statusDoc && statusDoc.last_revision && typeof statusDoc.last_revision === 'object' ? statusDoc.last_revision : {};
        var revAt = String(lastRev.at || '');
        if ((revisedAt && revisedAt !== beforeRevisedAt) || (revAt && revAt !== beforeRevAt && lastRev.draft_id === d.id)) {
          window.clearInterval(revPollTimer);
          revPollTimer = null;
          revising[d.id] = false;
          syncMsg = 'The agent revised the draft. Review the updated draft in Ready for review.';
          syncTone = 'ok';
          loadData();
          return;
        }
        if (tries >= 36) {
          window.clearInterval(revPollTimer);
          revPollTimer = null;
          revising[d.id] = false;
          revErrors[d.id] = 'The revision is still running on GitHub. Refresh the page in a minute.';
          render();
        }
      });
    }, 5000);
  }

  function askAgent(d) {
    revising[d.id] = true;
    delete revErrors[d.id];
    render();
    if (apiMode === 'remote') {
      var beforeRevisedAt = '';
      var beforeRevAt = '';
      (remoteDrafts || []).forEach(function (x) { if (x && x.id === d.id) beforeRevisedAt = String(x.revised_at || ''); });
      if (remoteStatus && remoteStatus.last_revision && remoteStatus.last_revision.draft_id === d.id) {
        beforeRevAt = String(remoteStatus.last_revision.at || '');
      }
      deskPost('revise', { draft_id: d.id, notes: d.notes }).then(function (res) {
        return res.json().catch(function () { return { ok: false, error: 'HTTP ' + res.status }; });
      }).then(function (js) {
        if (!js || !js.ok) throw new Error((js && js.error) || 'Unknown error');
        waitForRevision(d, beforeRevisedAt, beforeRevAt);
      }).catch(function (err) {
        revising[d.id] = false;
        revErrors[d.id] = err.message || String(err);
        render();
      });
      return;
    }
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

  function equalizeCards() {
    document.querySelectorAll('.card-grid').forEach(function (grid) {
      grid.style.removeProperty('--card-h');
      var cards = grid.querySelectorAll('.card:not(.open)');
      var tallest = 0;
      cards.forEach(function (card) {
        tallest = Math.max(tallest, Math.ceil(card.getBoundingClientRect().height));
      });
      if (!tallest) return;
      grid.style.setProperty('--card-h', tallest + 'px');
      cards.forEach(function (card) {
        var overflow = card.scrollHeight - card.clientHeight;
        if (overflow > 0) tallest = Math.max(tallest, Math.ceil(card.getBoundingClientRect().height) + overflow);
      });
      grid.style.setProperty('--card-h', tallest + 'px');
    });
  }

  function scheduledRank(d) {
    if (d.status === 'scheduled') return 0;
    if (d.status === 'send_failed') return 1;
    if (d.status === 'approved') return 2;
    if (d.status === 'ready_for_delivery') return 3;
    return 4;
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
      if (isValidStoryUrl(s.url)) {
        block.append(el('a', { class: 'email-cta', href: s.url, target: '_blank', rel: 'noopener' },
          (s.cta || storyLinkLabel(s.url)) + ' \u2192'));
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

  function renderChecksPanel(d) {
    var body = el('div', { class: 'checks-body' });
    var errors = [];
    var warnings = [];
    var passed = 0;
    function addRow(ok, label, detail, level) {
      if (ok) {
        passed += 1;
      } else {
        var item = label + (detail ? ': ' + detail : '');
        if (level === 'error') errors.push(item);
        else warnings.push(item);
      }
      body.append(el('p', { class: 'check-row ' + (ok ? 'ok' : (level === 'error' ? 'bad' : 'warn')) },
        el('span', { class: 'check-dot', 'aria-hidden': 'true' }, ok ? '\u2713' : (level === 'error' ? '\u2715' : '!')),
        el('span', { class: 'check-label' }, label),
        detail ? el('span', { class: 'check-detail-inline' }, detail) : null
      ));
    }
    body.append(el('p', { class: 'checks-subtitle' }, 'Inbox and accessibility check'));
    var subject = d.subject || '';
    addRow(subject.length >= 25 && subject.length <= 70, 'Subject length', subject.length + ' characters (aim for 25 to 70)', 'warn');
    addRow(subject.length > 0 && subject !== subject.toUpperCase(), 'Subject is not all caps', '', 'warn');
    var pre = d.preheader || '';
    addRow(pre.length >= 30 && pre.length <= 140, 'Preview text', pre ? pre.length + ' characters (aim for 30 to 140)' : 'Missing preview text', 'warn');
    addRow(!!(d.intro && d.intro.trim()), 'Intro text', d.intro ? d.intro.split(/\s+/).length + ' words' : 'Missing intro', 'error');
    var storyOk = d.stories.length >= 2 && d.stories.length <= 5 && d.stories.every(function (s) { return isValidStoryUrl(s.url) && s.summary && s.heading; });
    addRow(storyOk, 'Stories and official links', d.stories.length + ' stories', 'error');
    var spotOk = !d.spotlight || isValidHttpUrl(d.spotlight.url);
    addRow(spotOk, 'Spotlight link', d.spotlight ? (d.spotlight.product || d.spotlight.heading || '') : 'No spotlight in this issue', 'error');
    var eventsOk = d.events.every(function (e) { return e.title && e.date; });
    addRow(eventsOk, 'Event dates', d.events.length ? d.events.length + ' events with a date' : 'No events in this issue', 'warn');
    var allText = [subject, pre, d.intro || ''].concat(d.stories.map(function (s) { return s.heading + ' ' + s.summary; })).join(' ');
    var hasPlaceholder = /\b(TODO|TBD|lorem ipsum|\[insert[^\]]*\]|placeholder)\b/i.test(allText);
    addRow(!hasPlaceholder, 'No placeholder text', hasPlaceholder ? 'Remove placeholder text before sending' : '', 'error');
    if (d.email_checks && Array.isArray(d.email_checks.checks) && d.email_checks.checks.length) {
      body.append(el('p', { class: 'checks-subtitle' }, 'Server email check'));
      d.email_checks.checks.forEach(function (c) {
        addRow(!!c.ok, c.label || c.id || 'Check', c.detail || '', c.level === 'error' ? 'error' : 'warn');
      });
    }
    body.append(el('p', { class: 'checks-subtitle' }, 'Link and claim check'));
    if (d.checks && Array.isArray(d.checks.links)) {
      var broken = d.checks.links.filter(function (l) { return !l.ok; });
      var brokenText = broken.map(function (l) {
        return l.url + (l.status ? ' (HTTP ' + l.status + ')' : (l.error ? ' (' + l.error + ')' : ''));
      });
      addRow(broken.length === 0, 'Broken links',
        broken.length
          ? broken.length + ' of ' + d.checks.links.length + ' links failed'
          : 'All links responded OK',
        'error');
      if (broken.length) {
        errors.pop();
      }
      brokenText.forEach(function (line) {
        errors.push('Broken link: ' + line);
        body.append(el('p', { class: 'check-detail broken-link' }, line));
      });
      var claims = Array.isArray(d.checks.claims) ? d.checks.claims : [];
      if (claims.length) {
        body.append(el('p', { class: 'check-detail' }, 'Check these claims against the source:'));
        claims.forEach(function (c) {
          var claimText = (c.field ? c.field + ': ' : '') + '\u201c' + c.claim + '\u201d';
          warnings.push('Claim to review: ' + claimText);
          body.append(el('p', { class: 'check-detail claim-warning' }, claimText));
        });
      } else {
        body.append(el('p', { class: 'check-detail' }, 'No number claims flagged outside the source text.'));
      }
    } else {
      body.append(el('p', { class: 'check-detail' }, 'Link and claim check runs when the next draft is published.'));
    }

    var status = errors.length ? 'error' : (warnings.length ? 'warn' : 'ok');
    var titleText = status === 'ok' ? 'No errors' : (status === 'warn' ? 'Warnings to review' : 'Errors to address before sending');
    var noteText = '';
    if (status === 'warn') noteText = 'Warnings to review. They may or may not impact email delivery.';
    if (status === 'error') noteText = 'Errors should be addressed before you send.';
    var countText = status === 'ok'
      ? passed + ' check' + (passed === 1 ? '' : 's') + ' passed'
      : (errors.length ? errors.length + ' error' + (errors.length === 1 ? '' : 's') : warnings.length + ' warning' + (warnings.length === 1 ? '' : 's'));

    var summary = el('summary', { class: 'checks-summary' },
      el('span', { class: 'checks-summary-line' },
        el('span', { class: 'check-dot', 'aria-hidden': 'true' }, status === 'ok' ? '\u2713' : (status === 'warn' ? '!' : '\u2715')),
        el('span', { class: 'checks-status-title' }, titleText),
        el('span', { class: 'checks-count' }, countText)
      ),
      el('span', { class: 'checks-summary-desc' }, 'Inbox, accessibility, link, claim, and server email checks for this draft. Select to show all checks.'),
      noteText ? el('span', { class: 'checks-summary-note' }, noteText) : null,
      status === 'error' ? el('span', { class: 'checks-error-list' },
        errors.map(function (line) {
          return el('span', { class: 'checks-error-item' }, '\u2022 ' + line);
        })
      ) : null
    );

    return el('details', { class: 'checks-panel checks-' + status, open: status === 'error' },
      summary,
      body
    );
  }

  function openEmail(d, returnFocus) {
    var emailNode = buildEmail(d);
    var desktopBtn = el('button', { type: 'button', class: 'btn btn-small', 'aria-pressed': 'true' }, 'Desktop');
    var mobileBtn = el('button', { type: 'button', class: 'btn btn-small secondary', 'aria-pressed': 'false' }, 'Mobile');
    function setView(mobile) {
      emailNode.classList.toggle('view-mobile', mobile);
      desktopBtn.className = 'btn btn-small' + (mobile ? ' secondary' : '');
      mobileBtn.className = 'btn btn-small' + (mobile ? '' : ' secondary');
      desktopBtn.setAttribute('aria-pressed', mobile ? 'false' : 'true');
      mobileBtn.setAttribute('aria-pressed', mobile ? 'true' : 'false');
    }
    desktopBtn.addEventListener('click', function () { setView(false); });
    mobileBtn.addEventListener('click', function () { setView(true); });
    var toolbar = el('div', { class: 'preview-view-bar' },
      el('span', { class: 'preview-view-label' }, 'Preview view'),
      el('div', { class: 'preview-view-buttons' }, desktopBtn, mobileBtn),
      mobileCheckNote('Check this email on a desktop before sending.')
    );
    setView(isMobileView());
    emailPreviewEl.replaceChildren(toolbar, renderChecksPanel(d), emailNode);
    lastFocus = returnFocus || document.activeElement;
    emailModalEl.hidden = false;
    document.body.classList.add('modal-open');
    emailCloseEl.focus();
  }

  function closeEmail(showSchedule) {
    if (emailModalEl.hidden) return;
    emailModalEl.hidden = true;
    if ((!discardModalEl || discardModalEl.hidden) && (!editModalEl || editModalEl.hidden) && (!scheduleModalEl || scheduleModalEl.hidden) && (!draftModalEl || draftModalEl.hidden)) {
      document.body.classList.remove('modal-open');
    }
    if (lastFocus && lastFocus.focus) lastFocus.focus();
    var draftId = scheduleAfterPreview;
    scheduleAfterPreview = null;
    if (showSchedule && draftId) {
      var approved = allDrafts().filter(function (x) { return x.id === draftId && x.status === 'approved'; })[0];
      if (approved) openSchedulePrompt(approved);
    }
  }

  function renderFailBanner(failed) {
    if (!failBannerEl) return;
    failBannerEl.hidden = !failed.length;
    if (!failed.length) {
      failListEl.replaceChildren();
      return;
    }
    failTitleEl.textContent = failed.length === 1
      ? '1 scheduled email failed to send'
      : failed.length + ' scheduled emails failed to send';
    failListEl.replaceChildren();
    failed.forEach(function (d) {
      failListEl.append(el('div', { class: 'fail-row' },
        el('p', { class: 'fail-text' },
          el('strong', null, d.subject || 'Untitled draft'),
          d.send_error ? ' \u2014 ' + d.send_error : ''
        ),
        el('button', {
          type: 'button',
          class: 'btn btn-small',
          onclick: function () { setDecision(d.id, { status: 'scheduled' }); }
        }, 'Retry scheduled send')
      ));
    });
  }

  function renderAlerts() {
    if (!alertBannerEl || !alertTitleEl || !alertListEl) return;
    var alerts = remoteStatus && Array.isArray(remoteStatus.alerts)
      ? remoteStatus.alerts.filter(function (a) { return a && typeof a === 'object'; })
      : [];
    if (!alerts.length) {
      alertBannerEl.hidden = true;
      alertListEl.replaceChildren();
      return;
    }
    alertBannerEl.hidden = false;
    alertTitleEl.textContent = alerts.length === 1 ? 'Agent run alert' : alerts.length + ' agent run alerts';
    alertListEl.replaceChildren();
    alerts.slice(0, 3).forEach(function (a) {
      var kindLabel = a.kind === 'agent_failed' ? 'Agent run failed' : String(a.kind || 'Alert').replace(/_/g, ' ');
      var row = el('div', { class: 'fail-row' },
        el('p', { class: 'fail-text' },
          el('strong', null, kindLabel),
          a.at ? ' \u2014 ' + formatDate(a.at) : '',
          a.message ? ': ' + a.message : ''
        )
      );
      if (a.run_url && isValidHttpUrl(a.run_url)) {
        row.append(el('a', { class: 'btn btn-small outline', href: a.run_url, target: '_blank', rel: 'noopener' }, 'Open run'));
      }
      alertListEl.append(row);
    });
  }

  function renderSourceHealth() {
    if (!sourceHealthEl || !sourceHealthListEl) return;
    var list = remoteStatus && Array.isArray(remoteStatus.source_health)
      ? remoteStatus.source_health.filter(function (s) { return s && typeof s === 'object'; })
      : [];
    if (!list.length) {
      sourceHealthEl.hidden = true;
      sourceHealthListEl.replaceChildren();
      return;
    }
    sourceHealthEl.hidden = false;
    sourceHealthListEl.replaceChildren();
    var labels = { live: 'Live', cache: 'Saved copy', failed: 'Failed', empty: 'Empty' };
    list.forEach(function (item) {
      var status = String(item.status || '');
      var row = el('div', { class: 'source-health-row' },
        el('span', { class: 'source-health-name' }, item.source || item.key || 'Source'),
        el('span', { class: 'source-health-pill ' + status }, labels[status] || status || 'Unknown'),
        el('span', { class: 'source-health-count' }, (typeof item.count === 'number' ? item.count : 0) + ' items')
      );
      if (item.error) row.append(el('span', { class: 'source-health-error' }, item.error));
      if (item.note) row.append(el('span', { class: 'source-health-note' }, item.note));
      sourceHealthListEl.append(row);
    });
  }

  function render() {
    var drafts = allDrafts();
    var review = drafts.filter(function (d) {
      return d.status === 'pending' || d.status === 'rejected';
    });
    var scheduled = drafts.filter(function (d) {
      return d.status === 'approved' || d.status === 'scheduled' || d.status === 'send_failed' || d.status === 'ready_for_delivery';
    });
    scheduled.sort(function (a, b) {
      var rank = scheduledRank(a) - scheduledRank(b);
      if (rank !== 0) return rank;
      if (a.status === 'scheduled' && b.status === 'scheduled') {
        return String(a.scheduled || '').localeCompare(String(b.scheduled || ''));
      }
      return String(b.created_at).localeCompare(String(a.created_at));
    });
    var sent = drafts.filter(function (d) { return d.status === 'sent'; });
    sent.sort(function (a, b) {
      return String(b.sent_at || '').localeCompare(String(a.sent_at || ''));
    });
    sent = sent.slice(0, 25);
    var discarded = drafts.filter(function (d) { return d.status === 'discarded'; });
    discarded.sort(function (a, b) {
      return String(b.at || b.created_at || '').localeCompare(String(a.at || a.created_at || ''));
    });
    var failed = drafts.filter(function (d) { return d.status === 'send_failed'; });
    var approvedOnly = drafts.filter(function (d) { return d.status === 'approved'; });
    if (discardApprovedEl) {
      discardApprovedEl.hidden = !localApi || !approvedOnly.length;
      discardApprovedEl.disabled = discardingApproved;
      discardApprovedEl.textContent = discardingApproved ? 'Discarding...' : 'Discard all approved';
    }

    if (statsReady) {
      statReviewEl.textContent = String(review.length);
      statScheduledEl.textContent = String(scheduled.length);
      if (statSentEl) statSentEl.textContent = String(sent.length);
    }
    renderAlerts();
    renderFailBanner(failed);
    renderSourceHealth();
    renderClickReport();
    renderSubscribers();
    renderSync();
    renderRunAgent();
    if (resetBtnEl) resetBtnEl.hidden = !localApi;
    renderStatus();
    renderCompileTray();
    renderSection(reviewListEl, reviewCountEl, review,
      'No drafts are ready for review. New agent drafts will appear here.', true);
    renderSection(scheduledListEl, scheduledCountEl, scheduled,
      'No approved or scheduled drafts yet. Approve a draft to move it here.', false);
    renderSection(sentListEl, sentCountEl, sent,
      'No sent emails yet. A scheduled draft moves here after the email goes out.', false);
    sentCountEl.textContent = sent.length + ' sent';
    if (discardedSectionEl) discardedSectionEl.hidden = !discarded.length;
    if (discardedListEl && discardedCountEl) {
      renderSection(discardedListEl, discardedCountEl, discarded,
        'No discarded drafts.', false);
    }
    equalizeCards();
  }

  function isTestClickId(id) {
    return /^test-/i.test(String(id || ''));
  }

  function renderClickReport() {
    if (!clickReportEl || !clickReportListEl) return;
    var entries = Object.keys(remoteClicks || {}).map(function (id) {
      return { id: id, entry: remoteClicks[id] };
    }).filter(function (row) {
      var entry = row.entry;
      if (!entry || typeof entry !== 'object') return false;
      if (isTestClickId(row.id)) return false;
      return Number(entry.clicks || 0) > 0 || Number(entry.opens || 0) > 0;
    });
    if (!entries.length) {
      clickReportEl.hidden = true;
      clickReportListEl.replaceChildren();
      return;
    }
    entries.sort(function (a, b) {
      var at = String(a.entry.last_click_at || a.entry.last_open_at || '');
      var bt = String(b.entry.last_click_at || b.entry.last_open_at || '');
      return bt.localeCompare(at);
    });
    clickReportEl.hidden = false;
    clickReportListEl.replaceChildren();
    var totalClicks = 0;
    var totalOpens = 0;
    var people = {};
    entries.forEach(function (row) {
      var entry = row.entry;
      totalClicks += Number(entry.clicks || 0);
      totalOpens += Number(entry.opens || 0);
      var list = entry.people && typeof entry.people === 'object' ? entry.people : {};
      Object.keys(list).forEach(function (key) { people[key] = true; });
    });
    var peopleCount = Object.keys(people).length;
    clickReportListEl.append(el('p', { class: 'engagement-saved' },
      totalClicks + ' click' + (totalClicks === 1 ? '' : 's') + ', ' + totalOpens + ' open' + (totalOpens === 1 ? '' : 's') +
      (peopleCount ? ', ' + peopleCount + ' tracked ' + (peopleCount === 1 ? 'person' : 'people') : '') +
      ' across ' + entries.length + ' email' + (entries.length === 1 ? '' : 's') + '.'));
    entries.forEach(function (row) {
      var entry = row.entry;
      var subject = '';
      (remoteDrafts || []).forEach(function (x) {
        if (x && x.id === row.id) subject = text(x.subject);
      });
      var clicks = Number(entry.clicks || 0);
      var opens = Number(entry.opens || 0);
      var block = el('div', { class: 'click-issue' },
        el('p', { class: 'click-issue-title' },
          (subject || 'Draft ' + row.id) +
          ' \u00b7 ' + clicks + ' click' + (clicks === 1 ? '' : 's') +
          ', ' + opens + ' open' + (opens === 1 ? '' : 's')))
      var links = entry.links && typeof entry.links === 'object' ? entry.links : {};
      var rows = Object.keys(links).map(function (url) {
        var item = links[url] || {};
        return {
          url: url,
          label: text(item.label) || url,
          clicks: Number(item.clicks || 0)
        };
      }).filter(function (item) {
        return item.clicks > 0;
      }).sort(function (a, b) {
        return b.clicks - a.clicks;
      });
      if (!rows.length) {
        block.append(el('p', { class: 'meta' }, 'No link clicks in this email yet.'));
      } else {
        var list = el('ul', { class: 'click-list' });
        rows.forEach(function (item) {
          list.append(el('li', null,
            el('span', { class: 'click-label', title: item.url }, item.label),
            el('span', { class: 'click-count' }, String(item.clicks))));
        });
        block.append(list);
      }
      clickReportListEl.append(block);
    });
  }

  function renderSubscribers() {
    if (subscriberMsgEl) {
      subscriberMsgEl.textContent = subscriberMsg;
      subscriberMsgEl.className = 'run-msg' + (subscriberMsgTone ? ' ' + subscriberMsgTone : '');
    }
    if (subscriberAddEl) subscriberAddEl.disabled = !localApi;
    if (subscriberEmailEl) subscriberEmailEl.disabled = !localApi;
    if (subscriberRemoveBtnEl) subscriberRemoveBtnEl.disabled = !localApi;
    if (subscriberRemoveEmailEl) subscriberRemoveEmailEl.disabled = !localApi;
    if (subscriberImportEl) subscriberImportEl.disabled = !localApi;
    if (subscriberCsvEl) subscriberCsvEl.disabled = !localApi;
    if (!subscriberCountEl) return;
    if (!localApi) {
      subscriberCountEl.textContent = 'Sign in above with your desk account to manage subscribers.';
      return;
    }
    if (!subscribers.length) {
      subscriberCountEl.textContent = 'No subscribers yet. Add an email address or import a CSV file to start the list.';
      return;
    }
    subscriberCountEl.textContent = subscribers.length + (subscribers.length === 1 ? ' subscriber on the list.' : ' subscribers on the list.') + ' Emails are hidden.';
  }

  function loadSubscribers() {
    if (!localApi) {
      subscribers = [];
      renderSubscribers();
      return;
    }
    deskPost('subscribers', { op: 'list' }).then(function (res) {
      return res.json().catch(function () { return { ok: false, error: 'HTTP ' + res.status }; });
    }).then(function (js) {
      if (!js || !js.ok) throw new Error((js && js.error) || 'Could not load subscribers.');
      subscribers = Array.isArray(js.subscribers) ? js.subscribers : [];
      subscriberMsg = js.private_store === false ? (js.message || '') : '';
      subscriberMsgTone = js.private_store === false ? 'hint' : '';
      renderSubscribers();
    }).catch(function (err) {
      subscribers = [];
      subscriberMsg = err.message || String(err);
      subscriberMsgTone = 'error';
      renderSubscribers();
    });
  }

  function subscriberConfirmText(js, isImport) {
    var list = js && Array.isArray(js.unsubscribed) ? js.unsubscribed : [];
    if (list.length) {
      var lead = isImport ? 'These addresses in the CSV file unsubscribed from the newsletter:' : 'These addresses unsubscribed from the newsletter:';
      return lead + '\n' + list.join('\n') + '\n\nConfirm they asked to be readded before you ' + (isImport ? 'import them' : 'add them back') + '.';
    }
    return 'This address unsubscribed from the newsletter. Confirm they asked to be readded before you add them back.';
  }

  function subscriberAction(op, email, readdConfirmed) {
    subscriberMsg = '';
    subscriberMsgTone = '';
    email = String(email || '').trim();
    if (op === 'add' && !email) {
      subscriberMsg = 'Add an email address.';
      subscriberMsgTone = 'error';
      renderSubscribers();
      return;
    }
    if (op === 'remove' && !email) {
      subscriberMsg = 'Type the email address to remove.';
      subscriberMsgTone = 'error';
      renderSubscribers();
      return;
    }
    var body = { op: op, email: email };
    if (readdConfirmed) body.confirm_readd = true;
    deskPost('subscribers', body).then(function (res) {
      return res.json().catch(function () { return { ok: false, error: 'HTTP ' + res.status }; });
    }).then(function (js) {
      if (js && js.ok && js.needs_confirm) {
        if (window.confirm(subscriberConfirmText(js))) {
          subscriberAction(op, email, true);
        } else {
          subscriberMsg = 'Not added. The address stays unsubscribed.';
          subscriberMsgTone = 'hint';
          renderSubscribers();
        }
        return;
      }
      if (!js || !js.ok) throw new Error((js && js.error) || 'Could not save the subscriber list.');
      subscribers = Array.isArray(js.subscribers) ? js.subscribers : subscribers;
      if (op === 'add' && subscriberEmailEl) subscriberEmailEl.value = '';
      if (op === 'remove') {
        if (js.removed === false) {
          subscriberMsg = 'That email address is not on the list. No change.';
          subscriberMsgTone = 'hint';
        } else {
          subscriberMsg = 'Subscriber removed.';
          subscriberMsgTone = 'ok';
          if (subscriberRemoveEmailEl) subscriberRemoveEmailEl.value = '';
        }
      } else {
        subscriberMsg = js.readded ? 'Subscriber added after confirming they asked to be readded.' : 'Subscriber added.';
        subscriberMsgTone = 'ok';
      }
      renderSubscribers();
    }).catch(function (err) {
      subscriberMsg = err.message || String(err);
      subscriberMsgTone = 'error';
      renderSubscribers();
    });
  }

  function importSubscribersCsv(readdConfirmed) {
    subscriberMsg = '';
    subscriberMsgTone = '';
    var file = subscriberCsvEl && subscriberCsvEl.files && subscriberCsvEl.files[0];
    if (!file) {
      subscriberMsg = 'Choose a CSV file to import.';
      subscriberMsgTone = 'error';
      renderSubscribers();
      return;
    }
    if (file.size > 500000) {
      subscriberMsg = 'The CSV file is too large. The limit is 500 KB.';
      subscriberMsgTone = 'error';
      renderSubscribers();
      return;
    }
    subscriberMsg = 'Importing ' + file.name + '...';
    subscriberMsgTone = 'hint';
    renderSubscribers();
    var reader = new FileReader();
    reader.onload = function () {
      var body = { op: 'import', csv: String(reader.result || '') };
      if (readdConfirmed) body.confirm_readd = true;
      deskPost('subscribers', body).then(function (res) {
        return res.json().catch(function () { return { ok: false, error: 'HTTP ' + res.status }; });
      }).then(function (js) {
        if (js && js.ok && js.needs_confirm) {
          if (window.confirm(subscriberConfirmText(js, true))) {
            importSubscribersCsv(true);
          } else {
            subscriberMsg = 'Import cancelled. Unsubscribed addresses were not added.';
            subscriberMsgTone = 'hint';
            renderSubscribers();
          }
          return;
        }
        if (!js || !js.ok) throw new Error((js && js.error) || 'Could not import the CSV file.');
        subscribers = Array.isArray(js.subscribers) ? js.subscribers : subscribers;
        var added = Number(js.added || 0);
        var readded = Number(js.readded || 0);
        var parts = [];
        if (added) parts.push('Imported ' + added + (added === 1 ? ' subscriber.' : ' subscribers.'));
        if (readded) parts.push('Re-added ' + readded + (readded === 1 ? ' unsubscribed address' : ' unsubscribed addresses') + ' after confirmation.');
        if (js.duplicates) parts.push(Number(js.duplicates) + ' already on the list.');
        if (js.invalid) parts.push(Number(js.invalid) + ' skipped because the address was not valid.');
        if (!parts.length) parts.push('No changes.');
        subscriberMsg = parts.join(' ');
        subscriberMsgTone = 'ok';
        if (subscriberCsvEl) subscriberCsvEl.value = '';
        renderSubscribers();
      }).catch(function (err) {
        subscriberMsg = err.message || String(err);
        subscriberMsgTone = 'error';
        renderSubscribers();
      });
    };
    reader.onerror = function () {
      subscriberMsg = 'Could not read the CSV file.';
      subscriberMsgTone = 'error';
      renderSubscribers();
    };
    reader.readAsText(file);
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
      if (!isValidStoryUrl(s.url)) throw new Error('Only official AssetWorks or YouTube links allowed');
      ['heading', 'summary'].forEach(function (key) {
        if (typeof s[key] !== 'string' || !s[key].trim()) throw new Error('Missing story ' + key);
      });
      return {
        heading: String(s.heading).slice(0, 180),
        summary: String(s.summary).slice(0, 1200),
        reason: typeof s.reason === 'string' ? s.reason.slice(0, 400) : '',
        cta: typeof s.cta === 'string' ? s.cta.slice(0, 80) : '',
        url: s.url,
        source: typeof s.source === 'string' ? s.source.slice(0, 40) : '',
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

  function waitForAgentRun(before, startedAt) {
    var tries = 0;
    var started = Number(startedAt) || Date.now();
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
        var ranAt = Date.parse(String((status && status.last_run) || ''));
        var fresh = isNaN(ranAt) || ranAt >= started - 10000;
        if (runStamp(status, drafts) !== before && fresh) {
          window.clearInterval(runPollTimer);
          runPollTimer = null;
          return loadData().then(function () {
            var failed = remoteStatus && remoteStatus.status === 'failed';
            runningAgent = false;
            runAgentMsg = failed
              ? 'The agent run failed on GitHub. No new draft was created. See the run history.'
              : 'Agent run complete. A new draft was published.';
            runAgentTone = failed ? 'error' : 'ok';
            finishRunProgress(failed, failed ? runAgentMsg : '');
            render();
          });
        }
        if (tries >= 36) {
          window.clearInterval(runPollTimer);
          runPollTimer = null;
          stopRunProgressPoll();
          runningAgent = false;
          runAgentMsg = 'The agent run is still going on GitHub. Refresh the page in a minute to see the new draft.';
          runAgentTone = 'hint';
          if (runProgress) runProgress.stage = 'Still running on GitHub';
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
        runAgentMsg = 'Sign in above to run the agent manually.';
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
        var startedAt = Date.now();
        var steering = steeringNoteEl ? steeringNoteEl.value.trim() : '';
        runningAgent = true;
        runProgress = { stage: 'Starting the run on GitHub', detail: '', error: '', steps: [] };
        renderRunAgent();
        deskPost('run', { steering: steering }).then(function (res) {
          return res.json().catch(function () { return { ok: false, error: 'HTTP ' + res.status }; });
        }).then(function (js) {
          if (!js || !js.ok) throw new Error((js && js.error) || 'Unknown error');
          runAgentMsg = js.message || 'Agent run started on GitHub.';
          runAgentTone = 'hint';
          renderRunAgent();
          startRemoteProgressPoll();
          waitForAgentRun(before, startedAt);
        }).catch(function (err) {
          runningAgent = false;
          runAgentMsg = err.message || String(err);
          runAgentTone = 'error';
          finishRunProgress(true, runAgentMsg);
          render();
        });
        return;
      }
      if (!localAiReady) {
        runAgentMsg = 'No model key found. Add a free model key (GROQ_API_KEY, OPENROUTER_API_KEY, or GEMINI_API_KEY) to .env and restart server.py.';
        runAgentTone = 'error';
        renderRunAgent();
        return;
      }
      runningAgent = true;
      runProgress = { stage: 'Starting the agent', detail: '', error: '', steps: [] };
      renderRunAgent();
      startLocalProgressPoll();
      deskPost('run', { steering: steeringNoteEl ? steeringNoteEl.value.trim() : '' }).then(function (res) {
        return res.json().catch(function () { return { ok: false, error: 'HTTP ' + res.status }; });
      }).then(function (js) {
        if (!js || !js.ok) throw new Error((js && js.error) || 'Unknown error');
        return loadData().then(function () {
          runningAgent = false;
          runAgentMsg = js.message || 'Agent run complete.';
          runAgentTone = 'ok';
          finishRunProgress(false, '');
          render();
        });
      }).catch(function (err) {
        runningAgent = false;
        runAgentMsg = err.message || String(err);
        runAgentTone = 'error';
        finishRunProgress(true, runAgentMsg);
        render();
      });
    });
  }

  if (runAgentMobileBtnEl && runAgentBtnEl) {
    runAgentMobileBtnEl.addEventListener('click', function () { runAgentBtnEl.click(); });
  }
  if (helperAgentBtnEl) helperAgentBtnEl.addEventListener('click', function () { openHelperModal('agent', helperAgentBtnEl); });
  if (helperSourcesBtnEl) helperSourcesBtnEl.addEventListener('click', function () { openHelperModal('sources', helperSourcesBtnEl); });
  if (helperSubsBtnEl) helperSubsBtnEl.addEventListener('click', function () { openHelperModal('subs', helperSubsBtnEl); });
  if (helperCloseEl) helperCloseEl.addEventListener('click', closeHelperModal);
  if (helperModalEl) helperModalEl.addEventListener('click', function (event) {
    if (event.target && event.target.getAttribute('data-close') === 'true') closeHelperModal();
  });

  resetBtnEl.addEventListener('click', function () {
    localDecisions = {};
    if (!localApi) decisions = {};
    imports = [];
    editing = {};
    revising = {};
    revErrors = {};
    sendMode = {};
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

  emailCloseEl.addEventListener('click', function () { closeEmail(true); });
  emailModalEl.addEventListener('click', function (event) {
    if (event.target && event.target.getAttribute('data-close') === 'true') closeEmail(false);
  });
  if (draftCloseEl) draftCloseEl.addEventListener('click', closeDraftModal);
  if (draftModalEl) draftModalEl.addEventListener('click', function (event) {
    if (event.target && event.target.getAttribute('data-close') === 'true') closeDraftModal();
  });
  if (editCloseEl) editCloseEl.addEventListener('click', function () { closeEditModal(); });
  if (editModalEl) editModalEl.addEventListener('click', function (event) {
    if (event.target && event.target.getAttribute('data-close') === 'true') closeEditModal();
  });
  if (scheduleCloseEl) scheduleCloseEl.addEventListener('click', closeScheduleModal);
  if (scheduleModalEl) scheduleModalEl.addEventListener('click', function (event) {
    if (event.target && event.target.getAttribute('data-close') === 'true') closeScheduleModal();
  });
  if (discardCloseEl) discardCloseEl.addEventListener('click', closeDiscardModal);
  if (discardCancelEl) discardCancelEl.addEventListener('click', closeDiscardModal);
  if (discardConfirmEl) discardConfirmEl.addEventListener('click', submitDiscardModal);
  if (discardModalEl) discardModalEl.addEventListener('click', function (event) {
    if (event.target && event.target.getAttribute('data-close') === 'true') closeDiscardModal();
  });
  if (discardGoodEl) discardGoodEl.addEventListener('click', function () {
    discardRating = discardRating === 'up' ? '' : 'up';
    if (discardErrorEl) discardErrorEl.hidden = true;
    updateDiscardRating();
  });
  if (discardBadEl) discardBadEl.addEventListener('click', function () {
    discardRating = discardRating === 'down' ? '' : 'down';
    if (discardErrorEl) discardErrorEl.hidden = true;
    updateDiscardRating();
  });
  document.addEventListener('keydown', function (event) {
    if (event.key !== 'Escape') return;
    if (helperModalEl && !helperModalEl.hidden) closeHelperModal();
    else if (!emailModalEl.hidden) closeEmail(false);
    else if (draftModalEl && !draftModalEl.hidden) closeDraftModal();
    else if (discardModalEl && !discardModalEl.hidden) closeDiscardModal();
    else if (editModalEl && !editModalEl.hidden) closeEditModal();
    else if (scheduleModalEl && !scheduleModalEl.hidden) closeScheduleModal();
  });

  function loadJson(url) {
    return fetch(url, { cache: 'no-store' }).then(function (res) {
      if (!res.ok) throw new Error('HTTP ' + res.status);
      return res.json();
    });
  }

  function loadPublicDesk() {
    var base = trimUrl(apiConfig.apiUrl || DEFAULT_API_URL);
    return fetch(base + '/api/desk?action=public_state', { cache: 'no-store' }).then(function (res) {
      if (!res.ok) throw new Error('HTTP ' + res.status);
      return res.json();
    }).catch(function () {
      return loadJson('data/desk.json').catch(function () { return null; });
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
      }).then(function () { loadSubscribers(); });
    }
    return loadPublicDesk().then(function (doc) {
      if (localApi) return;
      var shared = doc && doc.decisions ? normalizeDecisions(doc.decisions) : {};
      decisions = Object.assign({}, shared);
      renderSubscribers();
      render();
    });
  }

  function refreshClicks() {
    if (document.hidden) return;
    loadJson(CLICKS_URL).then(function (clicksDoc) {
      var next = clicksDoc && clicksDoc.drafts && typeof clicksDoc.drafts === 'object' ? clicksDoc.drafts : {};
      if (JSON.stringify(next) !== JSON.stringify(remoteClicks)) {
        remoteClicks = next;
        render();
      }
    }).catch(function () {});
  }

  function reloadSharedData() {
    return Promise.all([
      loadJson(DATA_URL).catch(function () { return null; }),
      loadJson(STATUS_URL).catch(function () { return null; }),
      loadJson(CLICKS_URL).catch(function () { return null; })
    ]).then(function (results) {
      var dataDoc = results[0];
      var status = results[1];
      var clicksDoc = results[2];
      var changed = false;
      if (dataDoc && Array.isArray(dataDoc.drafts) && JSON.stringify(dataDoc.drafts) !== JSON.stringify(remoteDrafts)) {
        remoteDrafts = dataDoc.drafts;
        changed = true;
      }
      if (status && JSON.stringify(status) !== JSON.stringify(remoteStatus)) {
        remoteStatus = status;
        changed = true;
      }
      if (clicksDoc) {
        var clicks = clicksDoc.drafts && typeof clicksDoc.drafts === 'object' ? clicksDoc.drafts : {};
        if (JSON.stringify(clicks) !== JSON.stringify(remoteClicks)) {
          remoteClicks = clicks;
          changed = true;
        }
      }
      if (changed) render();
    });
  }

  function refreshShared() {
    if (document.hidden) return;
    if (runningAgent || compiling) return;
    if (Object.keys(editing).some(function (k) { return editing[k]; })) return;
    if (Object.keys(sendMode).some(function (k) { return sendMode[k]; })) return;
    if (Object.keys(revising).some(function (k) { return revising[k]; })) return;
    reloadSharedData().catch(function () {});
    if (!localApi) {
      loadPublicDesk().then(function (doc) {
        if (localApi) return;
        var shared = doc && doc.decisions ? normalizeDecisions(doc.decisions) : {};
        if (JSON.stringify(shared) !== JSON.stringify(decisions)) {
          decisions = shared;
          render();
        }
      }).catch(function () {});
      return;
    }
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
      loadJson(STATUS_URL).catch(function () { return null; }),
      loadJson(CLICKS_URL).catch(function () { return null; })
    ]).then(function (results) {
      var dataDoc = results[0];
      remoteStatus = results[1];
      var clicksDoc = results[2];
      remoteDrafts = dataDoc && Array.isArray(dataDoc.drafts) ? dataDoc.drafts : [];
      remoteClicks = clicksDoc && clicksDoc.drafts && typeof clicksDoc.drafts === 'object' ? clicksDoc.drafts : {};
      render();
      return loadDesk();
    }).then(function () {
      statsReady = true;
      render();
    }, function () {
      statsReady = true;
      render();
    });
  }

  function isMobileView() {
    return window.matchMedia('(max-width: 760px)').matches;
  }

  function setSectionCollapsed(section, collapsed) {
    section.classList.toggle('mobile-collapsed', collapsed);
    var btn = section.querySelector('.collapse-toggle');
    if (btn) {
      var titleEl = section.querySelector('.section-head h2, .source-health-head h2');
      var title = titleEl ? titleEl.textContent.trim() : '';
      btn.setAttribute('aria-expanded', collapsed ? 'false' : 'true');
      btn.setAttribute('aria-label', (collapsed ? 'Show ' : 'Hide ') + title);
    }
  }

  function setupMobileCollapse() {
    var sections = document.querySelectorAll('.board-section, #click-report, #source-health, #subscriber-panel');
    sections.forEach(function (section) {
      var head = section.querySelector('.section-head, .source-health-head');
      if (!head) return;
      var btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'collapse-toggle';
      btn.setAttribute('aria-expanded', 'true');
      btn.setAttribute('aria-label', 'Hide section');
      btn.addEventListener('click', function (ev) {
        ev.stopPropagation();
        if (!isMobileView()) return;
        setSectionCollapsed(section, !section.classList.contains('mobile-collapsed'));
        if (!section.classList.contains('mobile-collapsed')) equalizeCards();
      });
      head.appendChild(btn);
      head.classList.add('has-collapse');
      head.addEventListener('click', function (ev) {
        if (!isMobileView()) return;
        if (ev.target.closest('button, a, input, textarea, select, label, summary')) return;
        setSectionCollapsed(section, !section.classList.contains('mobile-collapsed'));
        if (!section.classList.contains('mobile-collapsed')) equalizeCards();
      });
      setSectionCollapsed(section, isMobileView());
    });

    function openHashSection() {
      if (!isMobileView()) return;
      var target = document.getElementById((window.location.hash || '').slice(1));
      if (!target) return;
      var section = target.closest('.board-section, #click-report, #source-health, #subscriber-panel');
      if (section && section.classList.contains('mobile-collapsed')) {
        setSectionCollapsed(section, false);
        equalizeCards();
      }
    }

    document.addEventListener('click', function (ev) {
      var link = ev.target.closest('a[href^="#"]');
      if (!link) return;
      window.setTimeout(openHashSection, 0);
    });
    window.addEventListener('hashchange', openHashSection);
    openHashSection();

    var wasMobile = isMobileView();
    window.addEventListener('resize', function () {
      var nowMobile = isMobileView();
      if (nowMobile === wasMobile) return;
      wasMobile = nowMobile;
      sections.forEach(function (section) {
        setSectionCollapsed(section, nowMobile);
      });
      renderConnect();
    });
  }

  function init() {
    if (!decisions || typeof decisions !== 'object' || Array.isArray(decisions)) decisions = {};
    if (!Array.isArray(imports)) imports = [];
    if (!apiConfig || typeof apiConfig !== 'object') apiConfig = { apiUrl: '', token: '', username: '' };
    if (!apiConfig.token) apiConfig = { apiUrl: apiConfig.apiUrl || '', token: '', username: apiConfig.username || '' };
    if (apiUrlEl) apiUrlEl.value = apiConfig.apiUrl || DEFAULT_API_URL;
    if (apiUrlEl) {
      apiUrlEl.addEventListener('change', function () { renderConnect(); });
    }
    if (apiUsernameEl) apiUsernameEl.value = apiConfig.username || '';
    if (apiPasswordEl) apiPasswordEl.value = '';
    normalizePicks();
    if (compileNotesEl) compileNotesEl.value = picks.notes;
    if (steeringNoteEl) {
      steeringNoteEl.value = steeringNote;
      steeringNoteEl.addEventListener('input', function () {
        steeringNote = steeringNoteEl.value;
        save(STEERING_KEY, steeringNote);
      });
    }
    autoConnecting = !!(apiConfig.apiUrl && apiConfig.token);
    setupMobileCollapse();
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
        requiredApprovals = Number(js.required_approvals) > 0 ? Number(js.required_approvals) : 1;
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

    function closeMobileConnect() {
      mobileConnectOpen = false;
      renderConnect();
    }

    if (mobileSigninEl) {
      mobileSigninEl.addEventListener('click', function () {
        mobileConnectOpen = true;
        apiConnectMsg = '';
        apiConnectTone = '';
        if (apiUrlEl && !apiUrlEl.value) apiUrlEl.value = apiConfig.apiUrl || DEFAULT_API_URL;
        if (apiUsernameEl) apiUsernameEl.value = apiConfig.username || '';
        if (apiPasswordEl) apiPasswordEl.value = '';
        renderConnect();
        if (!(apiMode === 'remote' && localApi) && apiUsernameEl) apiUsernameEl.focus();
      });
    }
    if (connectCloseEl) connectCloseEl.addEventListener('click', closeMobileConnect);
    if (connectBackdropEl) connectBackdropEl.addEventListener('click', closeMobileConnect);
    if (connectSignoutEl) connectSignoutEl.addEventListener('click', function () { signOutRemote('Signed out.'); });
    document.addEventListener('keydown', function (ev) {
      if (ev.key === 'Escape' && mobileConnectOpen) closeMobileConnect();
    });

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

    [apiUsernameEl, apiPasswordEl].forEach(function (input) {
      if (!input) return;
      input.addEventListener('keydown', function (ev) {
        if (ev.key === 'Enter') {
          ev.preventDefault();
          if (apiSaveEl) apiSaveEl.click();
        }
      });
    });

    if (discardApprovedEl) discardApprovedEl.addEventListener('click', discardApprovedDrafts);
    if (subscriberAddEl) {
      subscriberAddEl.addEventListener('click', function () {
        subscriberAction('add', subscriberEmailEl ? subscriberEmailEl.value : '');
      });
    }
    if (subscriberRemoveBtnEl) {
      subscriberRemoveBtnEl.addEventListener('click', function () {
        subscriberAction('remove', subscriberRemoveEmailEl ? subscriberRemoveEmailEl.value : '');
      });
    }
    if (subscriberRemoveEmailEl) {
      subscriberRemoveEmailEl.addEventListener('keydown', function (ev) {
        if (ev.key === 'Enter') {
          ev.preventDefault();
          subscriberAction('remove', subscriberRemoveEmailEl.value);
        }
      });
    }
    if (subscriberImportEl) subscriberImportEl.addEventListener('click', importSubscribersCsv);
    if (subscriberEmailEl) {
      subscriberEmailEl.addEventListener('keydown', function (ev) {
        if (ev.key === 'Enter') {
          ev.preventDefault();
          subscriberAction('add', subscriberEmailEl.value);
        }
      });
    }
    window.setInterval(refreshShared, 10000);

    var equalizeTimer = null;
    window.addEventListener('resize', function () {
      window.clearTimeout(equalizeTimer);
      equalizeTimer = window.setTimeout(equalizeCards, 150);
    });
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(equalizeCards);

    var backToTopEl = document.getElementById('back-to-top');
    if (backToTopEl) {
      var updateBackToTop = function () {
        backToTopEl.hidden = window.scrollY < 400;
      };
      window.addEventListener('scroll', updateBackToTop, { passive: true });
      updateBackToTop();
    }
  }

  init();
})();
