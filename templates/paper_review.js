(function() {
  const cfgEl = document.getElementById('paper-config');
  const CFG = cfgEl ? JSON.parse(cfgEl.textContent) : {
    storageKey: 'paper_web_review_default',
    docTitle: 'Manuscript',
    exportPrefix: 'Paper_Review',
    isBilingual: true,
    primaryLang: 'en',
    defaultMode: 'side',
    tags: [
      { id: 'polish', label: '语言润色', color: '#0284c7' },
      { id: 'logic', label: '逻辑质疑', color: '#dc2626' },
      { id: 'data', label: '数据核对', color: '#d97706' },
      { id: 'format', label: '格式调整', color: '#7c3aed' },
      { id: 'other', label: '其他', color: '#475569' }
    ]
  };

  const STORAGE_KEY = CFG.storageKey;
  const TAG_MAP = {};
  (CFG.tags || []).forEach(function(t) { TAG_MAP[t.id] = t; });
  const VERSION_INFO = CFG.versionInfo || { id: 'v1', label: 'v1', createdAt: '', note: '' };
  const VERSION_HISTORY = Array.isArray(CFG.versionHistory) ? CFG.versionHistory : [];
  const DEFAULT_COMPARE_ID = VERSION_HISTORY.length > 0 ? VERSION_HISTORY[VERSION_HISTORY.length - 1].id : '';

  const state = {
    mode: CFG.defaultMode || 'side',
    theme: 'light',
    review: false,
    showDiff: Boolean(CFG.defaultShowDiff),
    drawer: false,
    drawerFilter: 'all', // 'all' | 'baseline' | 'open' | 'edits' | tagId
    compareVersionId: DEFAULT_COMPARE_ID,
    edits: {},           // key -> { key, bid, lang, sec, origHtml, origText, newHtml, newText, ts }
    comments: [],        // { id, key, bid, lang, sec, tag, author?, quote, text, status, ts }
    snapshots: []        // { id, label, ts, edits, comments }
  };

  const origCache = {};
  const mathHtmlMap = {};  // normalized LaTeX expr -> native <math>...</math> HTML
  let baselineDiffs = {};
  let activeBaselineLabel = '';
  let activeEditKey = null;
  let activeEditOrigHtml = null;
  let storageWarned = false;
  let pendingSel = null;
  let toastTimer = null;

  function slotKey(bid, lang) { return bid + '::' + lang; }

  function tagInfo(tagId) {
    return TAG_MAP[tagId] || TAG_MAP['other'] || { id: 'other', label: '其他', color: '#475569' };
  }

  function showToast(msg, isError) {
    const el = document.getElementById('toast');
    if (!el) return;
    el.textContent = msg;
    el.classList.toggle('error', Boolean(isError));
    el.classList.add('show');
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(function() {
      el.classList.remove('show', 'error');
    }, isError ? 5500 : 2600);
  }

  function normalizeEditableSignature(htmlStr) {
    const tmp = document.createElement('div');
    tmp.innerHTML = sanitizeEditableHtml(htmlStr || '');
    tmp.querySelectorAll('br').forEach(function(br) {
      br.replaceWith(document.createTextNode('\n'));
    });
    tmp.querySelectorAll('div, p').forEach(function(blk) {
      if (blk.previousSibling) blk.insertAdjacentText('beforebegin', '\n');
    });
    tmp.querySelectorAll('math').forEach(function(m) {
      const ann = m.querySelector('annotation');
      const tok = ann ? ('$' + ann.textContent.trim() + '$') : m.textContent.trim();
      m.replaceWith(document.createTextNode(tok));
    });
    tmp.querySelectorAll('.math-inline-fallback[data-tex]').forEach(function(el) {
      const tex = (el.getAttribute('data-tex') || '').trim();
      el.replaceWith(document.createTextNode(tex ? ('$' + tex + '$') : el.textContent));
    });
    return tmp.textContent
      .replace(/[ \t\f\v]+/g, ' ')
      .replace(/ *\n */g, '\n')
      .replace(/\n{3,}/g, '\n\n')
      .trim();
  }

  function extractTextFromHtml(htmlStr) {
    const tmp = document.createElement('div');
    tmp.innerHTML = htmlStr || '';
    return extractReadableText(tmp);
  }

  function getActiveEditTarget() {
    if (!activeEditKey) return null;
    const parts = activeEditKey.split('::');
    if (parts.length !== 2) return null;
    const row = document.querySelector('.rev-row[data-bid="' + parts[0] + '"]');
    if (!row) return null;
    const slot = row.querySelector('.rev-slot[data-lang="' + parts[1] + '"]');
    if (!slot) return null;
    const txtEl = slot.querySelector('.txt');
    if (!txtEl) return null;
    return { bid: parts[0], lang: parts[1], slot: slot, txtEl: txtEl };
  }

  function hasUnsavedEdit() {
    const t = getActiveEditTarget();
    if (!t || activeEditOrigHtml === null) return false;
    return normalizeEditableSignature(t.txtEl.innerHTML) !== normalizeEditableSignature(activeEditOrigHtml);
  }

  function resolveActiveEditBeforeAction(nextActionLabel) {
    const t = getActiveEditTarget();
    if (!t) {
      activeEditKey = null;
      activeEditOrigHtml = null;
      return true;
    }
    if (!hasUnsavedEdit()) {
      t.txtEl.removeAttribute('contenteditable');
      activeEditKey = null;
      activeEditOrigHtml = null;
      return true;
    }
    const saveFirst = confirm(
      '当前段落有未保存的修改（即将' + (nextActionLabel || '切换操作') + '）。\n' +
      '点击“确定”先保存修改，点击“取消”放弃本次未保存改动。'
    );
    if (saveFirst) {
      commitEdit(t.bid, t.lang);
      return true;
    }
    t.txtEl.removeAttribute('contenteditable');
    activeEditKey = null;
    activeEditOrigHtml = null;
    return true;
  }

  function expandEditableMath(mathEl) {
    if (!mathEl || !mathEl.parentNode) return;
    let tex = '';
    if (mathEl.tagName && mathEl.tagName.toLowerCase() === 'math') {
      const ann = mathEl.querySelector('annotation');
      tex = ann ? ann.textContent.trim() : mathEl.textContent.trim();
    } else {
      tex = (mathEl.getAttribute('data-tex') || mathEl.textContent || '').trim();
    }
    if (!tex) return;
    const txtNode = document.createTextNode('$' + tex + '$');
    mathEl.parentNode.replaceChild(txtNode, mathEl);
    try {
      const range = document.createRange();
      const sel = window.getSelection();
      range.setStart(txtNode, 1);
      range.setEnd(txtNode, txtNode.nodeValue.length - 1);
      sel.removeAllRanges();
      sel.addRange(range);
    } catch (e) {}
  }

  function extractReadableText(rootEl) {
    const clone = rootEl.cloneNode(true);
    clone.querySelectorAll('math').forEach(function(m) {
      const ann = m.querySelector('annotation');
      const tok = ann ? ('$' + ann.textContent.trim() + '$') : m.textContent.trim();
      m.replaceWith(document.createTextNode(tok));
    });
    clone.querySelectorAll('.math-inline-fallback[data-tex]').forEach(function(el) {
      const tex = (el.getAttribute('data-tex') || '').trim();
      el.replaceWith(document.createTextNode(tex ? ('$' + tex + '$') : el.textContent));
    });
    return clone.textContent.replace(/\s+/g, ' ').trim();
  }

  function escapeHtml(s) {
    return String(s).replace(/[&<>"']/g, function(ch) {
      return ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[ch];
    });
  }

  function normalizeTexKey(tex) {
    return String(tex || '').trim().replace(/\s+/g, ' ');
  }

  function collectMathFromHtml(htmlStr) {
    if (!htmlStr || htmlStr.indexOf('<math') === -1) return;
    const tmp = document.createElement('div');
    tmp.innerHTML = htmlStr;
    tmp.querySelectorAll('math').forEach(function(m) {
      const ann = m.querySelector('annotation');
      if (!ann) return;
      const key = normalizeTexKey(ann.textContent);
      if (key && !mathHtmlMap[key]) {
        mathHtmlMap[key] = m.outerHTML;
      }
    });
  }

  function buildMathCache() {
    document.querySelectorAll('main math').forEach(function(m) {
      const ann = m.querySelector('annotation');
      if (!ann) return;
      const key = normalizeTexKey(ann.textContent);
      if (key && !mathHtmlMap[key]) {
        mathHtmlMap[key] = m.outerHTML;
      }
    });
    if (CFG.baselineOrigHtml) {
      Object.values(CFG.baselineOrigHtml).forEach(collectMathFromHtml);
    }
    VERSION_HISTORY.forEach(function(entry) {
      if (entry && entry.slots) {
        Object.values(entry.slots).forEach(collectMathFromHtml);
      }
    });
  }

  const LATEX_SYMBOLS = {
    alpha: 'α', beta: 'β', gamma: 'γ', delta: 'δ', epsilon: 'ε', varepsilon: 'ε',
    zeta: 'ζ', eta: 'η', theta: 'θ', vartheta: 'ϑ', kappa: 'κ', lambda: 'λ',
    mu: 'μ', nu: 'ν', xi: 'ξ', pi: 'π', rho: 'ρ', sigma: 'σ', tau: 'τ',
    phi: 'φ', varphi: 'φ', chi: 'χ', psi: 'ψ', omega: 'ω',
    Gamma: 'Γ', Delta: 'Δ', Theta: 'Θ', Lambda: 'Λ', Xi: 'Ξ', Pi: 'Π',
    Sigma: 'Σ', Phi: 'Φ', Psi: 'Ψ', Omega: 'Ω',
    times: '×', cdot: '·', pm: '±', mp: '∓', div: '÷',
    le: '≤', leq: '≤', ge: '≥', geq: '≥', ne: '≠', neq: '≠',
    approx: '≈', sim: '∼', simeq: '≃', equiv: '≡', propto: '∝',
    infty: '∞', partial: '∂', nabla: '∇',
    to: '→', rightarrow: '→', leftarrow: '←', Rightarrow: '⇒', Leftarrow: '⇐',
    leftrightarrow: '↔', in: '∈', notin: '∉', subset: '⊂', subseteq: '⊆',
    sum: '∑', prod: '∏', int: '∫', circ: '°', ell: 'ℓ'
  };

  function readBracedArg(s, idx) {
    if (idx >= s.length || s[idx] !== '{') return null;
    let depth = 0;
    let start = idx + 1;
    for (let i = idx; i < s.length; i++) {
      if (s[i] === '{') depth++;
      else if (s[i] === '}') {
        depth--;
        if (depth === 0) return { content: s.slice(start, i), next: i + 1 };
      }
    }
    return null;
  }

  function renderLatexMiniHtml(rawTex) {
    const s = String(rawTex || '').trim();
    let out = '';
    let i = 0;
    while (i < s.length) {
      const ch = s[i];
      if (ch === '\\') {
        if (i + 1 < s.length && /[,;:! ]/.test(s[i + 1])) {
          out += (s[i + 1] === '!') ? '' : '&thinsp;';
          i += 2;
          continue;
        }
        const m = s.slice(i + 1).match(/^[A-Za-z]+/);
        if (m) {
          const cmd = m[0];
          i += 1 + cmd.length;
          if (cmd === 'mathrm' || cmd === 'text' || cmd === 'operatorname') {
            const grp = readBracedArg(s, i);
            if (grp) {
              out += '<span style="font-style:normal">' + renderLatexMiniHtml(grp.content) + '</span>';
              i = grp.next;
              continue;
            }
          } else if (cmd === 'mathbf' || cmd === 'boldsymbol' || cmd === 'bm') {
            const grp = readBracedArg(s, i);
            if (grp) {
              out += '<strong>' + renderLatexMiniHtml(grp.content) + '</strong>';
              i = grp.next;
              continue;
            }
          } else if (cmd === 'mathit' || cmd === 'emph') {
            const grp = readBracedArg(s, i);
            if (grp) {
              out += '<em>' + renderLatexMiniHtml(grp.content) + '</em>';
              i = grp.next;
              continue;
            }
          } else if (cmd === 'frac') {
            const g1 = readBracedArg(s, i);
            if (g1) {
              const g2 = readBracedArg(s, g1.next);
              if (g2) {
                out += '<span class="math-frac"><span>' + renderLatexMiniHtml(g1.content) + '</span><span>' + renderLatexMiniHtml(g2.content) + '</span></span>';
                i = g2.next;
                continue;
              }
            }
          } else if (cmd === 'left' || cmd === 'right' || cmd === 'displaystyle') {
            continue;
          } else if (Object.prototype.hasOwnProperty.call(LATEX_SYMBOLS, cmd)) {
            out += LATEX_SYMBOLS[cmd];
            continue;
          } else if (/^(ln|log|exp|sin|cos|tan|min|max|hat|bar|tilde|vec|sqrt)$/.test(cmd)) {
            if (cmd === 'sqrt') {
              const grp = readBracedArg(s, i);
              if (grp) {
                out += '√(' + renderLatexMiniHtml(grp.content) + ')';
                i = grp.next;
                continue;
              }
            }
            const grp = readBracedArg(s, i);
            if (grp && (cmd === 'hat' || cmd === 'bar' || cmd === 'tilde' || cmd === 'vec')) {
              const mark = cmd === 'hat' ? '\u0302' : (cmd === 'bar' ? '\u0304' : (cmd === 'tilde' ? '\u0303' : '\u20d7'));
              out += renderLatexMiniHtml(grp.content) + mark;
              i = grp.next;
              continue;
            }
            out += '<span style="font-style:normal">' + cmd + '</span>';
            continue;
          }
          out += escapeHtml(cmd);
          continue;
        }
        out += escapeHtml(s[i + 1] || '');
        i += 2;
        continue;
      }
      if (ch === '_' || ch === '^') {
        const tag = ch === '_' ? 'sub' : 'sup';
        i++;
        if (s[i] === '{') {
          const grp = readBracedArg(s, i);
          if (grp) {
            out += '<' + tag + '>' + renderLatexMiniHtml(grp.content) + '</' + tag + '>';
            i = grp.next;
            continue;
          }
        } else if (i < s.length) {
          if (s[i] === '\\') {
            const mc = s.slice(i + 1).match(/^[A-Za-z]+/);
            if (mc && Object.prototype.hasOwnProperty.call(LATEX_SYMBOLS, mc[0])) {
              out += '<' + tag + '>' + LATEX_SYMBOLS[mc[0]] + '</' + tag + '>';
              i += 1 + mc[0].length;
              continue;
            }
          }
          out += '<' + tag + '>' + (/[A-Za-z]/.test(s[i]) ? ('<em>' + escapeHtml(s[i]) + '</em>') : escapeHtml(s[i])) + '</' + tag + '>';
          i++;
          continue;
        }
        continue;
      }
      if (ch === '{' || ch === '}') {
        i++;
        continue;
      }
      if (/[A-Za-z]/.test(ch)) {
        out += '<em>' + escapeHtml(ch) + '</em>';
        i++;
        continue;
      }
      if (ch === '-') {
        out += '−';
        i++;
        continue;
      }
      out += escapeHtml(ch);
      i++;
    }
    return out;
  }

  function renderMathTokenHtml(dollarTok) {
    const tex = normalizeTexKey(dollarTok.slice(1, -1));
    if (!tex) return escapeHtml(dollarTok);
    if (Object.prototype.hasOwnProperty.call(mathHtmlMap, tex)) {
      return mathHtmlMap[tex];
    }
    return '<span class="math-inline-fallback" data-tex="' + escapeHtml(tex) + '">' + renderLatexMiniHtml(tex) + '</span>';
  }

  const INLINE_MATH_TOKEN_RE = /\$[^$\n]+?\$/g;

  function renderPlainWithMathHtml(text) {
    const s = String(text || '');
    if (s.indexOf('$') === -1) return escapeHtml(s);
    let out = '';
    let pos = 0;
    INLINE_MATH_TOKEN_RE.lastIndex = 0;
    let m;
    while ((m = INLINE_MATH_TOKEN_RE.exec(s)) !== null) {
      if (m.index > pos) out += escapeHtml(s.slice(pos, m.index));
      out += renderMathTokenHtml(m[0]);
      pos = m.index + m[0].length;
    }
    if (pos < s.length) out += escapeHtml(s.slice(pos));
    return out;
  }

  function sanitizeEditableHtml(htmlStr) {
    if (!htmlStr) return '';
    const tmp = document.createElement('div');
    tmp.innerHTML = String(htmlStr);
    tmp.querySelectorAll('script, iframe, object, embed, style, link, meta, base, form').forEach(function(el) {
      el.remove();
    });
    tmp.querySelectorAll('*').forEach(function(el) {
      Array.from(el.attributes || []).forEach(function(attr) {
        const name = attr.name.toLowerCase();
        const val = String(attr.value || '').trim().toLowerCase();
        if (name.startsWith('on') || name === 'srcdoc') {
          el.removeAttribute(attr.name);
        } else if ((name === 'href' || name === 'src' || name === 'xlink:href') && /^(javascript|vbscript|data:text\/html)/i.test(val)) {
          el.removeAttribute(attr.name);
        }
      });
    });
    return tmp.innerHTML;
  }

  function renderRichMathHtml(htmlStr) {
    const safeHtml = sanitizeEditableHtml(htmlStr);
    if (!safeHtml || safeHtml.indexOf('$') === -1) return safeHtml;
    const tmp = document.createElement('div');
    tmp.innerHTML = safeHtml;
    const walker = document.createTreeWalker(tmp, NodeFilter.SHOW_TEXT);
    const targets = [];
    let node;
    while ((node = walker.nextNode())) {
      if (!node.nodeValue || node.nodeValue.indexOf('$') === -1) continue;
      if (node.parentElement && node.parentElement.closest('math, code, pre, script, style')) continue;
      targets.push(node);
    }
    targets.forEach(function(txtNode) {
      const rendered = renderPlainWithMathHtml(txtNode.nodeValue);
      if (rendered === escapeHtml(txtNode.nodeValue)) return;
      const fragWrap = document.createElement('span');
      fragWrap.innerHTML = rendered;
      const frag = document.createDocumentFragment();
      while (fragWrap.firstChild) frag.appendChild(fragWrap.firstChild);
      txtNode.parentNode.replaceChild(frag, txtNode);
    });
    return tmp.innerHTML;
  }

  function tokenizeForDiff(text, lang) {
    const s = String(text || '');
    const mathRe = /\$[^$\n]+?\$/g;
    const tokens = [];
    let pos = 0;
    let m;
    function pushText(seg) {
      if (!seg) return;
      const parts = (lang === 'zh')
        ? (seg.match(/[A-Za-z0-9.\-_%]+|[\u4e00-\u9fff]|\s+|[^\sA-Za-z0-9\u4e00-\u9fff]/g) || [])
        : (seg.match(/\S+|\s+/g) || []);
      for (let k = 0; k < parts.length; k++) tokens.push(parts[k]);
    }
    while ((m = mathRe.exec(s)) !== null) {
      if (m.index > pos) pushText(s.slice(pos, m.index));
      tokens.push(m[0]);
      pos = m.index + m[0].length;
    }
    if (pos < s.length) pushText(s.slice(pos));
    return tokens;
  }

  function renderDiffToken(tok, cls) {
    const isMath = tok.length >= 3 && tok[0] === '$' && tok[tok.length - 1] === '$' && tok.indexOf('\n') === -1;
    const inner = isMath ? renderMathTokenHtml(tok) : escapeHtml(tok);
    if (!cls) return inner;
    const isWs = !isMath && /^\s+$/.test(tok);
    if (cls === 'del') return '<del class="d-del' + (isWs ? ' d-ws' : '') + '">' + inner + '</del>';
    return '<ins class="d-ins' + (isWs ? ' d-ws' : '') + '">' + inner + '</ins>';
  }

  function computeDiffHtml(oldStr, newStr, lang) {
    const a = tokenizeForDiff(oldStr, lang);
    const b = tokenizeForDiff(newStr, lang);
    const n = a.length, m = b.length;
    if (n * m > 220000) {
      return '<del class="d-del">' + renderPlainWithMathHtml(oldStr) + '</del> <ins class="d-ins">' + renderPlainWithMathHtml(newStr) + '</ins>';
    }
    const dp = Array.from({ length: n + 1 }, function() { return new Int32Array(m + 1); });
    for (let i = n - 1; i >= 0; i--) {
      for (let j = m - 1; j >= 0; j--) {
        if (a[i] === b[j]) dp[i][j] = dp[i + 1][j + 1] + 1;
        else dp[i][j] = dp[i + 1][j] >= dp[i][j + 1] ? dp[i + 1][j] : dp[i][j + 1];
      }
    }
    const out = [];
    let i = 0, j = 0;
    while (i < n && j < m) {
      if (a[i] === b[j]) {
        out.push(renderDiffToken(a[i], ''));
        i++; j++;
      } else if (dp[i + 1][j] >= dp[i][j + 1]) {
        out.push(renderDiffToken(a[i], 'del'));
        i++;
      } else {
        out.push(renderDiffToken(b[j], 'ins'));
        j++;
      }
    }
    while (i < n) out.push(renderDiffToken(a[i++], 'del'));
    while (j < m) out.push(renderDiffToken(b[j++], 'ins'));
    return out.join('');
  }

  function initSlots() {
    document.querySelectorAll('.rev-slot').forEach(function(slot) {
      const row = slot.closest('.rev-row');
      const bid = row.getAttribute('data-bid');
      const lang = slot.getAttribute('data-lang');
      const key = slotKey(bid, lang);
      const txtEl = slot.querySelector('.txt');
      origCache[key] = {
        html: txtEl.innerHTML,
        text: extractReadableText(txtEl),
        sec: row.getAttribute('data-sec') || bid,
        bid: bid,
        lang: lang
      };
      txtEl.addEventListener('dblclick', function() {
        if (state.review) startEdit(bid, lang);
      });
    });
  }

  function rebuildBaselineDiffs(versionId) {
    baselineDiffs = {};
    activeBaselineLabel = '';
    let baseMap = null;
    if (VERSION_HISTORY.length > 0) {
      const entry = VERSION_HISTORY.find(function(v) { return v.id === versionId; }) || VERSION_HISTORY[VERSION_HISTORY.length - 1];
      if (entry) {
        state.compareVersionId = entry.id;
        baseMap = entry.slots || {};
        activeBaselineLabel = entry.label || entry.id;
      }
    } else if (CFG.baselineOrigHtml) {
      baseMap = CFG.baselineOrigHtml;
      activeBaselineLabel = CFG.baselineName || '上一版';
    }
    if (!baseMap) return;

    Object.keys(origCache).forEach(function(key) {
      if (!Object.prototype.hasOwnProperty.call(baseMap, key)) return;
      const cur = origCache[key];
      const tmp = document.createElement('div');
      tmp.innerHTML = baseMap[key];
      const prevText = extractReadableText(tmp);
      if (prevText !== cur.text) {
        baselineDiffs[key] = {
          key: key,
          bid: cur.bid,
          lang: cur.lang,
          sec: cur.sec,
          origHtml: baseMap[key],
          origText: prevText,
          newHtml: cur.html,
          newText: cur.text
        };
      }
    });
  }

  function renderVersionPanel() {
    const curEl = document.getElementById('ver-current');
    if (curEl) {
      curEl.textContent = (VERSION_INFO.label || VERSION_INFO.id || 'v1') + (VERSION_INFO.createdAt ? ' · ' + VERSION_INFO.createdAt : '');
    }
    const noteEl = document.getElementById('ver-note');
    if (noteEl) noteEl.textContent = VERSION_INFO.note || '';

    const wrapEl = document.getElementById('ver-compare-wrap');
    const selEl = document.getElementById('ver-compare-select');
    if (wrapEl && selEl) {
      if (VERSION_HISTORY.length > 0) {
        wrapEl.style.display = 'block';
        selEl.innerHTML = '';
        VERSION_HISTORY.slice().reverse().forEach(function(v) {
          const opt = document.createElement('option');
          opt.value = v.id;
          const cnt = typeof v.changedCount === 'number' ? v.changedCount : Object.keys(v.slots || {}).length;
          opt.textContent = (v.label || v.id) + ' (' + cnt + '处差异)';
          if (v.id === state.compareVersionId) opt.selected = true;
          selEl.appendChild(opt);
        });
      } else {
        wrapEl.style.display = 'none';
      }
    }

    const snapList = document.getElementById('ver-snap-list');
    if (!snapList) return;
    snapList.innerHTML = '';
    (state.snapshots || []).forEach(function(snap) {
      const row = document.createElement('div');
      row.className = 'ver-snap-item';
      const nE = Object.keys(snap.edits || {}).length;
      const nC = (snap.comments || []).length;
      row.innerHTML =
        '<span class="ver-snap-name" title="' + escapeHtml(snap.label + ' · ' + snap.ts + ' (' + nE + '改/' + nC + '批)') + '">' +
          escapeHtml(snap.label) +
        '</span>' +
        '<span class="ver-snap-btns">' +
          '<button type="button" data-act="restore">恢复</button>' +
          '<button type="button" class="del" data-act="del" title="删除快照">&times;</button>' +
        '</span>';
      row.querySelector('[data-act="restore"]').onclick = function() {
        if (!confirm('确认恢复到本地快照“' + snap.label + '”？当前未保存的修改将被替换。')) return;
        state.edits = JSON.parse(JSON.stringify(snap.edits || {}));
        state.comments = JSON.parse(JSON.stringify(snap.comments || []));
        activeEditKey = null;
        activeEditOrigHtml = null;
        saveStorage();
        renderAllSlots();
        updateStatsAndDrawer();
        showToast('已恢复快照：' + snap.label);
      };
      row.querySelector('[data-act="del"]').onclick = function() {
        state.snapshots = state.snapshots.filter(function(x) { return x.id !== snap.id; });
        saveStorage();
        renderVersionPanel();
      };
      snapList.appendChild(row);
    });
  }

  window.selectBaselineVersion = function(versionId) {
    resolveActiveEditBeforeAction('切换对比基准');
    rebuildBaselineDiffs(versionId);
    if (!state.showDiff && Object.keys(baselineDiffs).length > 0) {
      state.showDiff = true;
      document.getElementById('btn-diff-view').classList.toggle('active', true);
    }
    saveStorage();
    renderVersionPanel();
    renderAllSlots();
    updateStatsAndDrawer();
    showToast('已切换对比基准：' + (activeBaselineLabel || versionId));
  };

  window.saveLocalSnapshot = function() {
    const defName = '快照 ' + new Date().toLocaleTimeString('zh-CN', { hour12: false, hour: '2-digit', minute: '2-digit' });
    const name = prompt('输入本地审阅快照名称（保存当前全部编辑与批注）：', defName);
    if (name === null) return;
    const label = name.trim() || defName;
    const snap = {
      id: 'snap_' + Date.now(),
      label: label,
      ts: new Date().toLocaleString('zh-CN', { hour12: false }),
      edits: JSON.parse(JSON.stringify(state.edits)),
      comments: JSON.parse(JSON.stringify(state.comments))
    };
    state.snapshots = [snap].concat(state.snapshots || []).slice(0, 15);
    saveStorage();
    renderVersionPanel();
    showToast('已保存本地快照：' + label);
  };

  function saveStorage() {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify({
        mode: state.mode,
        theme: state.theme,
        review: state.review,
        showDiff: state.showDiff,
        compareVersionId: state.compareVersionId,
        edits: state.edits,
        comments: state.comments,
        snapshots: state.snapshots
      }));
      storageWarned = false;
      return true;
    } catch (e) {
      if (typeof console !== 'undefined' && console.error) {
        console.error('[paper-web-review] localStorage save failed:', e);
      }
      if (!storageWarned) {
        storageWarned = true;
        showToast('⚠ 浏览器本地存储空间已满（多个本地 HTML 共享约 5 MB），改动仅暂存于当前页面。请立即“导出 JSON”备份，并可清理旧版网页缓存。', true);
      } else {
        showToast('⚠ 写入本地存储失败，请立即“导出 JSON”备份当前修改。', true);
      }
      return false;
    }
  }

  function loadStorage() {
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      if (!raw) {
        if (Array.isArray(CFG.initialComments) && CFG.initialComments.length > 0) {
          state.comments = CFG.initialComments.map(function(c) {
            return Object.assign({ tag: 'other', status: 'open' }, c);
          });
        }
        return;
      }
      const d = JSON.parse(raw);
      if (d.mode && (CFG.isBilingual || d.mode === CFG.primaryLang)) state.mode = d.mode;
      if (d.theme) state.theme = d.theme;
      if (typeof d.review === 'boolean') state.review = d.review;
      if (typeof d.showDiff === 'boolean') state.showDiff = d.showDiff;
      if (typeof d.compareVersionId === 'string' && d.compareVersionId) state.compareVersionId = d.compareVersionId;
      if (d.edits) state.edits = d.edits;
      if (Array.isArray(d.comments)) {
        state.comments = d.comments.map(function(c) {
          return Object.assign({ tag: 'other', status: 'open' }, c);
        });
      }
      if (Array.isArray(d.snapshots)) state.snapshots = d.snapshots;
    } catch (e) {}
  }

  function renderAllSlots() {
    document.querySelectorAll('.rev-slot').forEach(function(slot) {
      const row = slot.closest('.rev-row');
      const bid = row.getAttribute('data-bid');
      const lang = slot.getAttribute('data-lang');
      const key = slotKey(bid, lang);
      const txtEl = slot.querySelector('.txt');

      slot.querySelectorAll('.slot-toolbar, .edit-controls, .diff-preview, .cmt-thread, .cmt-composer').forEach(function(el) { el.remove(); });
      slot.classList.remove('has-baseline', 'has-edit', 'has-comment', 'is-editing');

      const base = baselineDiffs[key];
      const ed = state.edits[key];
      if (base) slot.classList.add('has-baseline');
      if (ed) {
        txtEl.innerHTML = renderRichMathHtml(ed.newHtml);
        slot.classList.add('has-edit');
      } else if (origCache[key]) {
        txtEl.innerHTML = origCache[key].html;
      }

      const cmts = state.comments.filter(function(c) { return c.key === key; });
      if (cmts.length > 0) slot.classList.add('has-comment');

      const tb = document.createElement('div');
      tb.className = 'slot-toolbar';
      if (base) {
        const bBase = document.createElement('button');
        bBase.className = 'slot-pill base-badge';
        bBase.textContent = '相对上版已改';
        bBase.title = '点击切换修订对比';
        bBase.onclick = function() { toggleDiffView(); };
        tb.appendChild(bBase);
      }
      if (ed) {
        const bEd = document.createElement('button');
        bEd.className = 'slot-pill edit-badge';
        bEd.textContent = '本轮已改';
        bEd.title = '点击编辑此段';
        bEd.onclick = function() { startEdit(bid, lang); };
        tb.appendChild(bEd);
      }
      if (cmts.length > 0) {
        const openN = cmts.filter(function(c) { return c.status !== 'resolved'; }).length;
        const bC = document.createElement('button');
        bC.className = 'slot-pill cmt-badge';
        bC.textContent = '💬 ' + cmts.length + (openN < cmts.length ? ' (' + openN + '待定)' : '');
        bC.onclick = function() { openCommentComposer(bid, lang, ''); };
        tb.appendChild(bC);
      }
      const btnEdit = document.createElement('button');
      btnEdit.className = 'slot-pill';
      btnEdit.textContent = '✎ 修改';
      btnEdit.onclick = function() { startEdit(bid, lang); };
      tb.appendChild(btnEdit);

      const btnCmt = document.createElement('button');
      btnCmt.className = 'slot-pill';
      btnCmt.textContent = '💬 批注';
      btnCmt.onclick = function() { openCommentComposer(bid, lang, ''); };
      tb.appendChild(btnCmt);

      slot.appendChild(tb);

      if (base && state.showDiff) {
        const dpBase = document.createElement('div');
        dpBase.className = 'diff-preview diff-baseline';
        const baseLbl = activeBaselineLabel ? ('相对 ' + escapeHtml(activeBaselineLabel) + ' 修订') : '相对上一版修订';
        dpBase.innerHTML = '<span class="diff-tag diff-tag-base">' + baseLbl + '</span>' + computeDiffHtml(base.origText, base.newText, lang);
        slot.appendChild(dpBase);
      }
      if (ed && state.showDiff) {
        const dp = document.createElement('div');
        dp.className = 'diff-preview';
        dp.innerHTML = '<span class="diff-tag">本轮修改对比</span>' + computeDiffHtml(ed.origText, ed.newText, lang);
        slot.appendChild(dp);
      }

      if (cmts.length > 0) {
        const thread = document.createElement('div');
        thread.className = 'cmt-thread';
        cmts.forEach(function(c) {
          const ti = tagInfo(c.tag);
          const card = document.createElement('div');
          card.className = 'cmt-card' + (c.status === 'resolved' ? ' resolved' : '');
          card.style.borderLeftColor = c.status === 'resolved' ? '#94a3b8' : ti.color;
          let htmlStr =
            '<div class="cmt-meta">' +
              '<span><span class="tag-badge" style="background:' + ti.color + '">' + escapeHtml(ti.label) + '</span>' +
              (c.author ? ' <span class="cmt-author">' + escapeHtml(c.author) + '</span>' : '') +
              ' · ' + escapeHtml(c.ts) + '</span>' +
              '<span>' + (c.status === 'resolved' ? '已解决' : '待处理') + '</span>' +
            '</div>';
          if (c.quote) htmlStr += '<div class="cmt-quote">“' + escapeHtml(c.quote) + '”</div>';
          htmlStr += '<div class="cmt-body">' + escapeHtml(c.text) + '</div>';
          htmlStr += '<div class="cmt-btns"><button data-act="toggle">' + (c.status === 'resolved' ? '重开' : '标记已解决') + '</button><button data-act="edit">编辑</button><button class="del" data-act="del">删除</button></div>';
          card.innerHTML = htmlStr;
          card.querySelector('[data-act="toggle"]').onclick = function() {
            c.status = (c.status === 'resolved') ? 'open' : 'resolved';
            saveStorage(); renderAllSlots(); updateStatsAndDrawer();
          };
          card.querySelector('[data-act="edit"]').onclick = function() {
            const updated = prompt('修改批注内容：', c.text);
            if (updated !== null && updated.trim()) {
              c.text = updated.trim();
              saveStorage(); renderAllSlots(); updateStatsAndDrawer();
            }
          };
          card.querySelector('[data-act="del"]').onclick = function() {
            state.comments = state.comments.filter(function(x) { return x.id !== c.id; });
            saveStorage(); renderAllSlots(); updateStatsAndDrawer();
          };
          thread.appendChild(card);
        });
        slot.appendChild(thread);
      }
    });
  }

  window.startEdit = function(bid, lang) {
    const key = slotKey(bid, lang);
    if (activeEditKey === key) return;
    if (activeEditKey) {
      resolveActiveEditBeforeAction('编辑其他段落');
      renderAllSlots();
    }
    const row = document.querySelector('.rev-row[data-bid="' + bid + '"]');
    if (!row) return;
    const slot = row.querySelector('.rev-slot[data-lang="' + lang + '"]');
    if (!slot) return;
    const txtEl = slot.querySelector('.txt');
    activeEditKey = key;
    activeEditOrigHtml = txtEl.innerHTML;

    if (!state.review) toggleReviewMode(true);
    slot.classList.add('is-editing');
    txtEl.querySelectorAll('math, .math-inline-fallback').forEach(function(m) {
      m.setAttribute('contenteditable', 'false');
      m.setAttribute('title', '点击展开为 $...$ 源码并编辑公式');
    });
    txtEl.setAttribute('contenteditable', 'true');
    txtEl.focus();

    const oldCtrl = slot.querySelector('.edit-controls');
    if (oldCtrl) oldCtrl.remove();

    const ctrl = document.createElement('div');
    ctrl.className = 'edit-controls';
    const bSave = document.createElement('button');
    bSave.className = 'btn-save';
    bSave.textContent = '✓ 保存修改';
    bSave.onclick = function() { commitEdit(bid, lang); };

    const bCancel = document.createElement('button');
    bCancel.className = 'btn-cancel';
    bCancel.textContent = '✕ 取消';
    bCancel.onclick = function() {
      txtEl.removeAttribute('contenteditable');
      txtEl.onclick = null;
      activeEditKey = null;
      activeEditOrigHtml = null;
      renderAllSlots();
    };

    const hint = document.createElement('span');
    hint.className = 'edit-hint';
    hint.textContent = '点击公式可展开编辑 · Ctrl+Enter 保存 · Esc 取消';

    ctrl.appendChild(bSave);
    ctrl.appendChild(bCancel);
    ctrl.appendChild(hint);

    if (baselineDiffs[key]) {
      const bPrev = document.createElement('button');
      bPrev.className = 'btn-revert';
      bPrev.textContent = '↶ 还原为上一版';
      bPrev.title = '退回到上一版本的原文并记为本轮修改';
      bPrev.onclick = function() {
        txtEl.innerHTML = baselineDiffs[key].origHtml;
        commitEdit(bid, lang);
      };
      ctrl.appendChild(bPrev);
    }
    if (state.edits[key]) {
      const bRev = document.createElement('button');
      bRev.className = 'btn-revert';
      bRev.textContent = baselineDiffs[key] ? '↺ 撤销本轮修改' : '↺ 恢复原文';
      bRev.onclick = function() {
        delete state.edits[key];
        activeEditKey = null;
        activeEditOrigHtml = null;
        saveStorage(); renderAllSlots(); updateStatsAndDrawer();
      };
      ctrl.appendChild(bRev);
    }
    txtEl.insertAdjacentElement('afterend', ctrl);

    txtEl.onclick = function(ev) {
      if (!slot.classList.contains('is-editing') || !ev.target || !ev.target.closest) return;
      const mEl = ev.target.closest('math, .math-inline-fallback[data-tex]');
      if (mEl && txtEl.contains(mEl)) {
        ev.preventDefault();
        ev.stopPropagation();
        expandEditableMath(mEl);
      }
    };

    txtEl.onkeydown = function(ev) {
      if (ev.key === 'Enter' && (ev.ctrlKey || ev.metaKey)) {
        ev.preventDefault();
        commitEdit(bid, lang);
      } else if (ev.key === 'Escape') {
        ev.preventDefault();
        txtEl.removeAttribute('contenteditable');
        txtEl.onclick = null;
        activeEditKey = null;
        activeEditOrigHtml = null;
        renderAllSlots();
      }
    };
  };

  function commitEdit(bid, lang) {
    const row = document.querySelector('.rev-row[data-bid="' + bid + '"]');
    if (!row) return;
    const slot = row.querySelector('.rev-slot[data-lang="' + lang + '"]');
    if (!slot) return;
    const txtEl = slot.querySelector('.txt');
    const key = slotKey(bid, lang);
    txtEl.removeAttribute('contenteditable');
    txtEl.onclick = null;
    txtEl.querySelectorAll('math, .math-inline-fallback').forEach(function(m) {
      m.removeAttribute('contenteditable');
      m.removeAttribute('title');
    });

    const newHtml = renderRichMathHtml(txtEl.innerHTML);
    const newText = extractTextFromHtml(newHtml);
    const orig = origCache[key];
    const origSig = normalizeEditableSignature(orig.html);
    const newSig = normalizeEditableSignature(newHtml);

    if (newText === orig.text && newSig === origSig) {
      delete state.edits[key];
    } else {
      state.edits[key] = {
        key: key,
        bid: bid,
        lang: lang,
        sec: row.getAttribute('data-sec') || bid,
        origHtml: orig.html,
        origText: orig.text,
        newHtml: newHtml,
        newText: newText,
        ts: new Date().toLocaleString('zh-CN', { hour12: false })
      };
    }
    activeEditKey = null;
    activeEditOrigHtml = null;
    const saved = saveStorage();
    renderAllSlots();
    updateStatsAndDrawer();
    if (saved) showToast('已保存修改 ✓');
  }

  function openCommentComposer(bid, lang, quote) {
    const row = document.querySelector('.rev-row[data-bid="' + bid + '"]');
    if (!row) return;
    const slot = row.querySelector('.rev-slot[data-lang="' + lang + '"]');
    if (!slot) return;
    if (!state.review) toggleReviewMode(true);
    slot.querySelectorAll('.cmt-composer').forEach(function(x) { x.remove(); });

    let selectedTag = (CFG.tags && CFG.tags[0]) ? CFG.tags[0].id : 'polish';
    const comp = document.createElement('div');
    comp.className = 'cmt-composer';

    const tagPickerHtml = '<div class="tag-picker">' + (CFG.tags || []).map(function(t) {
      const sel = t.id === selectedTag;
      return '<button type="button" class="tag-chip' + (sel ? ' selected' : '') + '" data-tag="' + t.id + '"' +
        (sel ? ' style="background:' + t.color + '"' : '') + '>' + escapeHtml(t.label) + '</button>';
    }).join('') + '</div>';

    comp.innerHTML =
      (quote ? '<div class="cmt-quote">选中文本：“' + escapeHtml(quote) + '”</div>' : '') +
      tagPickerHtml +
      '<textarea placeholder="输入修改建议或审稿批注（Ctrl+Enter 快速提交）..."></textarea>' +
      '<div class="cmt-composer-btns">' +
        '<button type="button" class="btn-cancel">取消</button>' +
        '<button type="button" class="btn-save">添加批注</button>' +
      '</div>';

    comp.querySelectorAll('.tag-chip').forEach(function(chip) {
      chip.onclick = function() {
        selectedTag = chip.getAttribute('data-tag');
        comp.querySelectorAll('.tag-chip').forEach(function(other) {
          const isSel = other.getAttribute('data-tag') === selectedTag;
          other.classList.toggle('selected', isSel);
          other.style.background = isSel ? tagInfo(selectedTag).color : '';
        });
      };
    });

    const ta = comp.querySelector('textarea');
    comp.querySelector('.btn-cancel').onclick = function() { comp.remove(); };
    comp.querySelector('.btn-save').onclick = function() {
      const val = ta.value.trim();
      if (!val) return;
      resolveActiveEditBeforeAction('添加批注');
      state.comments.push({
        id: 'c_' + Date.now() + '_' + Math.random().toString(36).slice(2, 6),
        key: slotKey(bid, lang),
        bid: bid,
        lang: lang,
        sec: row.getAttribute('data-sec') || bid,
        tag: selectedTag,
        quote: quote || '',
        text: val,
        status: 'open',
        ts: new Date().toLocaleString('zh-CN', { hour12: false })
      });
      saveStorage();
      renderAllSlots();
      updateStatsAndDrawer();
    };
    ta.onkeydown = function(ev) {
      if (ev.key === 'Enter' && (ev.ctrlKey || ev.metaKey)) {
        ev.preventDefault();
        comp.querySelector('.btn-save').click();
      } else if (ev.key === 'Escape') {
        comp.remove();
      }
    };
    slot.appendChild(comp);
    ta.focus();
  }

  function renderDrawerFilters() {
    const fc = document.getElementById('drawer-filters');
    if (!fc) return;
    const nBase = Object.keys(baselineDiffs).length;
    const filters = [{ id: 'all', label: '全部' }];
    if (nBase > 0) filters.push({ id: 'baseline', label: '版本变更 (' + nBase + ')' });
    filters.push(
      { id: 'open', label: '待处理' },
      { id: 'edits', label: '本轮修改' }
    );
    (CFG.tags || []).forEach(function(t) { filters.push({ id: t.id, label: t.label }); });

    fc.innerHTML = '';
    filters.forEach(function(f) {
      const btn = document.createElement('button');
      btn.className = 'filter-chip' + (state.drawerFilter === f.id ? ' active' : '');
      btn.textContent = f.label;
      btn.onclick = function() {
        state.drawerFilter = f.id;
        updateStatsAndDrawer();
      };
      fc.appendChild(btn);
    });
  }

  function updateStatsAndDrawer() {
    const baseArr = Object.values(baselineDiffs);
    const nBase = baseArr.length;
    const editsArr = Object.values(state.edits);
    const nEdits = editsArr.length;
    const nCmts = state.comments.length;
    const nOpen = state.comments.filter(function(c) { return c.status !== 'resolved'; }).length;
    document.getElementById('rev-stats').textContent = nBase > 0
      ? ('版本变更 ' + nBase + ' · 本轮改 ' + nEdits + ' · 批注 ' + nCmts + (nCmts > 0 ? ' (' + nOpen + '待处理)' : ''))
      : ('已修改 ' + nEdits + ' 处 · 批注 ' + nCmts + ' 条' + (nCmts > 0 ? ' (' + nOpen + '待处理)' : ''));
    document.getElementById('btn-drawer').textContent = '审阅面板 (' + (nBase + nEdits + nCmts) + ')';

    renderDrawerFilters();
    const dc = document.getElementById('drawer-content');
    if (nBase === 0 && nEdits === 0 && nCmts === 0) {
      dc.innerHTML = '<div class="drawer-empty">尚无修改或批注。<br/>开启左侧“修改与批注模式”后，点击或双击任意段落即可修改，或划选文本添加分类批注。</div>';
      return;
    }

    const f = state.drawerFilter;
    const showBase = (f === 'all' || f === 'baseline');
    const showEdits = (f === 'all' || f === 'edits');
    const filteredCmts = state.comments.filter(function(c) {
      if (f === 'all') return true;
      if (f === 'open') return c.status !== 'resolved';
      if (f === 'edits' || f === 'baseline') return false;
      return (c.tag || 'other') === f;
    });

    dc.innerHTML = '';
    let rendered = 0;

    if (showEdits) {
      editsArr.forEach(function(ed) {
        rendered++;
        const item = document.createElement('div');
        item.className = 'drawer-item';
        item.innerHTML =
          '<div class="drawer-item-loc">✎ [本轮修改 · ' + ed.lang.toUpperCase() + '] ' + escapeHtml(ed.sec) + '</div>' +
          '<div class="drawer-item-txt">' + computeDiffHtml(ed.origText, ed.newText, ed.lang) + '</div>';
        item.onclick = function() { jumpToSlot(ed.bid, ed.lang); };
        dc.appendChild(item);
      });
    }

    filteredCmts.forEach(function(c) {
      rendered++;
      const ti = tagInfo(c.tag);
      const item = document.createElement('div');
      item.className = 'drawer-item';
      item.innerHTML =
        '<div class="drawer-item-loc">' +
          '<span class="tag-badge" style="background:' + ti.color + '">' + escapeHtml(ti.label) + '</span>' +
          (c.author ? '<span class="cmt-author">' + escapeHtml(c.author) + '</span>' : '') +
          '<span>[' + c.lang.toUpperCase() + ' · ' + (c.status === 'resolved' ? '已解决' : '待处理') + '] ' + escapeHtml(c.sec) + '</span>' +
        '</div>' +
        (c.quote ? '<div class="cmt-quote">“' + escapeHtml(c.quote) + '”</div>' : '') +
        '<div class="drawer-item-txt">' + escapeHtml(c.text) + '</div>';
      item.onclick = function() { jumpToSlot(c.bid, c.lang); };
      dc.appendChild(item);
    });

    if (showBase) {
      baseArr.forEach(function(b) {
        rendered++;
        const item = document.createElement('div');
        item.className = 'drawer-item';
        item.innerHTML =
          '<div class="drawer-item-loc loc-base">⇄ [版本变更 · ' + b.lang.toUpperCase() + '] ' + escapeHtml(b.sec) + '</div>' +
          '<div class="drawer-item-txt">' + computeDiffHtml(b.origText, b.newText, b.lang) + '</div>';
        item.onclick = function() { jumpToSlot(b.bid, b.lang); };
        dc.appendChild(item);
      });
    }

    if (rendered === 0) {
      dc.innerHTML = '<div class="drawer-empty">当前筛选条件下暂无条目。</div>';
    }
  }

  function jumpToSlot(bid, lang) {
    const row = document.querySelector('.rev-row[data-bid="' + bid + '"]');
    if (!row) return;
    const slot = row.querySelector('.rev-slot[data-lang="' + lang + '"]') || row;
    slot.scrollIntoView({ behavior: 'smooth', block: 'center' });
    slot.classList.remove('rev-flash');
    void slot.offsetWidth;
    slot.classList.add('rev-flash');
  }

  const selPill = document.getElementById('sel-pill');
  document.addEventListener('mouseup', function(ev) {
    if (!state.review) { selPill.style.display = 'none'; return; }
    if (ev.target && ev.target.closest && ev.target.closest('#sel-pill, .cmt-composer, .edit-controls')) return;
    const sel = window.getSelection();
    if (!sel || sel.isCollapsed) { selPill.style.display = 'none'; return; }
    const q = sel.toString().trim();
    if (q.length < 2) { selPill.style.display = 'none'; return; }
    const anchorEl = sel.anchorNode.nodeType === 3 ? sel.anchorNode.parentElement : sel.anchorNode;
    const slot = anchorEl && anchorEl.closest ? anchorEl.closest('.rev-slot') : null;
    if (!slot || slot.classList.contains('is-editing')) { selPill.style.display = 'none'; return; }
    const row = slot.closest('.rev-row');
    pendingSel = {
      bid: row.getAttribute('data-bid'),
      lang: slot.getAttribute('data-lang'),
      quote: q.slice(0, 260)
    };
    const rect = sel.getRangeAt(0).getBoundingClientRect();
    selPill.style.left = Math.max(12, Math.min(window.innerWidth - 180, rect.left + rect.width / 2 - 75)) + 'px';
    selPill.style.top = Math.max(10, rect.top - 36) + 'px';
    selPill.style.display = 'block';
  });

  window.annotateSelection = function() {
    selPill.style.display = 'none';
    if (!pendingSel) return;
    openCommentComposer(pendingSel.bid, pendingSel.lang, pendingSel.quote);
    pendingSel = null;
  };

  window.setMode = function(m) {
    state.mode = m;
    document.documentElement.setAttribute('data-mode', m);
    document.querySelectorAll('.mode-grid .ui-btn').forEach(function(btn) {
      btn.classList.toggle('active', btn.getAttribute('data-set-mode') === m);
    });
    saveStorage();
  };

  window.setTheme = function(t) {
    state.theme = t;
    document.documentElement.setAttribute('data-theme', t);
    document.querySelectorAll('.theme-grid .ui-btn').forEach(function(btn) {
      btn.classList.toggle('active', btn.getAttribute('data-set-theme') === t);
    });
    saveStorage();
  };

  window.toggleReviewMode = function(force) {
    state.review = typeof force === 'boolean' ? force : !state.review;
    document.documentElement.setAttribute('data-review', state.review ? 'on' : 'off');
    document.getElementById('btn-review-mode').textContent = state.review ? '修改与批注模式：已开启 ✓' : '开启修改与批注模式';
    if (!state.review) selPill.style.display = 'none';
    saveStorage();
  };

  window.toggleDiffView = function() {
    resolveActiveEditBeforeAction('切换修订对比视图');
    state.showDiff = !state.showDiff;
    document.getElementById('btn-diff-view').classList.toggle('active', state.showDiff);
    saveStorage();
    renderAllSlots();
  };

  window.toggleDrawer = function(force) {
    state.drawer = typeof force === 'boolean' ? force : !state.drawer;
    document.documentElement.setAttribute('data-drawer', state.drawer ? 'open' : 'closed');
    document.getElementById('btn-drawer').classList.toggle('active', state.drawer);
    updateStatsAndDrawer();
  };

  function buildMarkdownReport(forAI) {
    const edits = Object.values(state.edits);
    const cmts = forAI
      ? state.comments.filter(function(c) { return c.status !== 'resolved'; })
      : state.comments;

    const lines = [];
    if (forAI) {
      lines.push('请根据以下我在论文网页审阅器中整理的直接修改与待处理批注，逐条核查并同步修订论文源文件（如双语请保持中英文一致），完成后重新生成审阅网页并汇报修改摘要：', '');
    }
    lines.push(
      '# ' + CFG.docTitle + ' — 审阅与修改记录',
      '',
      '- 导出时间：' + new Date().toLocaleString('zh-CN', { hour12: false }),
      '- 文本修改：' + edits.length + ' 处',
      '- 审稿批注：' + cmts.length + ' 条' + (forAI ? '（仅含待处理项）' : ''),
      '',
      '---',
      '',
      '## 一、文本直接修改（原文 vs 修改后）',
      ''
    );
    if (edits.length === 0) lines.push('（无文本修改）', '');
    edits.forEach(function(ed, idx) {
      lines.push('### ' + (idx + 1) + '. [' + ed.lang.toUpperCase() + '] ' + ed.sec + ' (`' + ed.bid + '`)');
      lines.push('- **原文：** ' + ed.origText);
      lines.push('- **修改后：** ' + ed.newText);
      lines.push('');
    });
    lines.push('---', '', '## 二、分类批注清单', '');
    if (cmts.length === 0) lines.push('（无批注）', '');
    cmts.forEach(function(c, idx) {
      const ti = tagInfo(c.tag);
      const authorPart = c.author ? (' · ' + c.author) : '';
      lines.push(
        '### ' + (idx + 1) + '. [' + ti.label + authorPart + ' · ' + c.lang.toUpperCase() + ' · ' + (c.status === 'resolved' ? '已解决' : '待处理') + '] ' + c.sec + ' (`' + c.bid + '`)'
      );
      if (c.quote) lines.push('- **引用片段：** ' + c.quote);
      lines.push('- **批注意见：** ' + c.text);
      lines.push('');
    });
    return lines.join('\n');
  }

  function copyTextRobust(text) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      return navigator.clipboard.writeText(text).catch(function() {
        return legacyCopy(text);
      });
    }
    return legacyCopy(text);
  }

  function legacyCopy(text) {
    return new Promise(function(resolve, reject) {
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.style.position = 'fixed';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      try {
        document.execCommand('copy');
        resolve();
      } catch (err) {
        reject(err);
      } finally {
        ta.remove();
      }
    });
  }

  window.copyForAI = function() {
    const edits = Object.values(state.edits);
    const openCmts = state.comments.filter(function(c) { return c.status !== 'resolved'; });
    if (edits.length === 0 && openCmts.length === 0) {
      showToast('当前没有待处理的修改或批注');
      return;
    }
    const md = buildMarkdownReport(true);
    copyTextRobust(md).then(function() {
      showToast('已复制 ' + edits.length + ' 处修改 + ' + openCmts.length + ' 条待处理批注，可直接粘贴给 AI！');
    }).catch(function() {
      exportMarkdown();
      showToast('剪贴板受限，已自动导出 .md 文件');
    });
  };

  function downloadFile(filename, content, mime) {
    const blob = new Blob([content], { type: mime });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(function() { URL.revokeObjectURL(url); }, 1000);
  }

  window.exportMarkdown = function() {
    if (Object.keys(state.edits).length === 0 && state.comments.length === 0) {
      showToast('当前还没有任何修改或批注');
      return;
    }
    downloadFile(CFG.exportPrefix + '_Revisions_and_Comments.md', buildMarkdownReport(false), 'text/markdown;charset=utf-8');
  };

  window.exportJson = function() {
    const payload = {
      schema: 'paper_web_review_v2',
      docTitle: CFG.docTitle,
      storageKey: STORAGE_KEY,
      exportedAt: new Date().toISOString(),
      edits: state.edits,
      comments: state.comments
    };
    downloadFile(CFG.exportPrefix + '_Revisions_Backup.json', JSON.stringify(payload, null, 2), 'application/json;charset=utf-8');
  };

  window.importJson = function(ev) {
    const file = ev.target.files && ev.target.files[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = function() {
      try {
        const data = JSON.parse(reader.result);
        if (data.edits) {
          const cleanEdits = {};
          Object.keys(data.edits).forEach(function(k) {
            const ed = Object.assign({}, data.edits[k]);
            if (ed.newHtml) ed.newHtml = sanitizeEditableHtml(ed.newHtml);
            if (ed.origHtml) ed.origHtml = sanitizeEditableHtml(ed.origHtml);
            cleanEdits[k] = ed;
          });
          state.edits = cleanEdits;
        }
        if (Array.isArray(data.comments)) {
          state.comments = data.comments.map(function(c) {
            return Object.assign({ tag: 'other', status: 'open' }, c);
          });
        }
        saveStorage();
        renderAllSlots();
        updateStatsAndDrawer();
        toggleDrawer(true);
        showToast('成功导入 ' + Object.keys(state.edits).length + ' 处修改和 ' + state.comments.length + ' 条批注');
      } catch (err) {
        alert('导入失败：JSON 格式无效。');
      }
      ev.target.value = '';
    };
    reader.readAsText(file, 'utf-8');
  };

  window.addEventListener('beforeunload', function(ev) {
    if (hasUnsavedEdit()) {
      ev.preventDefault();
      ev.returnValue = '';
    }
  });

  window.resetAll = function() {
    if (Object.keys(state.edits).length === 0 && state.comments.length === 0) return;
    if (!confirm('确认清空当前浏览器保存的全部修改与批注记录？此操作不可撤销。')) return;
    state.edits = {};
    state.comments = [];
    activeEditKey = null;
    activeEditOrigHtml = null;
    saveStorage();
    renderAllSlots();
    updateStatsAndDrawer();
    showToast('已清空全部修改与批注');
  };

  buildMathCache();
  initSlots();
  loadStorage();
  rebuildBaselineDiffs(state.compareVersionId);
  renderVersionPanel();
  setMode(state.mode);
  setTheme(state.theme);
  toggleReviewMode(state.review);
  document.getElementById('btn-diff-view').classList.toggle('active', state.showDiff);
  renderAllSlots();
  updateStatsAndDrawer();
  if (Object.keys(baselineDiffs).length > 0 || Object.keys(state.edits).length > 0 || state.comments.length > 0) {
    toggleDrawer(true);
  }
})();
