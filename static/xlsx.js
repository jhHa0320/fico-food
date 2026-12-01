/* Dependency-free .xlsx (OOXML) builder. Plain script: defines global buildXlsx(rows, opts) -> Uint8Array.
   opts: title (사진의 장부 제목, 선택), headerLines (제목 아래 글줄들), columnSpec ([{label, key}] 사진에 인쇄된 열 이름·순서),
         sheetName, lines (사진의 표 선 모양, 선택):
           { vertical: [열 번호…] 그 열의 왼쪽에 세로선 (0~ncol, 0=왼쪽 끝·ncol=오른쪽 끝은 outer 로),
             rows: 'transaction'(거래가 바뀔 때만 가로선) | 'every'(줄마다) | 'none',
             outer: 바깥 테두리, headerShaded: 열 이름 줄 회색 바탕 }
           lines 가 없으면 모든 칸에 선(격자).
         rows: 행 객체(키는 date…balance, extra) 또는 {_raw:[…]} (합계 줄 등을 칸 그대로).
   배치: 제목 → 머리 글줄 → 빈 줄 → 열 이름 → 데이터. 수식(<f>)은 쓰지 않는다. */
function buildXlsx(rows, opts) {
  'use strict';
  rows = rows || [];
  opts = opts || {};

  var ALL_COLS = ['date', 'gubun', 'account', 'desc', 'qty', 'price', 'amount', 'tax', 'txn', 'paid', 'balance'];
  var LABELS = { date: '날짜', gubun: '구분', account: '계정과목', desc: '적요', qty: '수량', price: '단가', amount: '금액', tax: '세액', txn: '거래금액', paid: '결제액', balance: '잔액' };
  var WIDTHS = { date: 12, gubun: 7, account: 10, desc: 40, qty: 8, price: 12, amount: 13, tax: 11, txn: 13, paid: 13, balance: 13 };
  var TEXT_COLS = { gubun: 1, account: 1, desc: 1 };
  var OPTIONAL = { qty: 1, price: 1, amount: 1, tax: 1 };  // 열 지정이 없을 때, 값이 하나도 없으면 뺀다
  // ---------- 스타일: 종류(숫자 형식·글꼴·바탕) × 테두리(왼·오·위·아래) 조합을 필요할 때 만든다 ----------
  var L = 1, R = 2, T = 4, B = 8;   // 테두리 비트. borders 의 순서 = 비트 값 (0~15)
  var KIND = {
    text:   { fmt: 0,   font: 0, fill: 0 },
    date:   { fmt: 164, font: 0, fill: 0 },
    qty:    { fmt: 165, font: 0, fill: 0 },
    price:  { fmt: 166, font: 0, fill: 0 },
    num:    { fmt: 167, font: 0, fill: 0 },
    header: { fmt: 0,   font: 1, fill: 0, center: true },
    headerS:{ fmt: 0,   font: 1, fill: 2, center: true },
    textB:  { fmt: 0,   font: 1, fill: 0 },
    numB:   { fmt: 167, font: 1, fill: 0 }
  };
  var xfList = [
    '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" applyFont="1"/>',                       // 0 기본
    '<xf numFmtId="0" fontId="2" fillId="0" borderId="0" xfId="0" applyFont="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf>'  // 1 제목
  ];
  var XF_TITLE = 1, xfIndex = {};
  function xf(kind, mask) {
    var id = kind + '|' + mask;
    if (xfIndex.hasOwnProperty(id)) return xfIndex[id];
    var k = KIND[kind];
    var x = '<xf numFmtId="' + k.fmt + '" fontId="' + k.font + '" fillId="' + k.fill + '" borderId="' + mask + '" xfId="0"' +
      (k.fmt ? ' applyNumberFormat="1"' : '') + ' applyFont="1"' + (k.fill ? ' applyFill="1"' : '') + ' applyBorder="1"' +
      (k.center ? ' applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf>' : '/>');
    xfIndex[id] = xfList.length;
    xfList.push(x);
    return xfIndex[id];
  }

  // ---------- helpers ----------
  function isNil(v) { return v === null || v === undefined; }
  function hasValue(v) { return !isNil(v) && v !== '' && !(typeof v === 'number' && !isFinite(v)); }

  function cleanXml(s) {
    s = String(s);
    // strip chars illegal in XML 1.0 (control chars, U+FFFE/FFFF, lone surrogates)
    s = s.replace(/[\u0000-\u0008\u000B\u000C\u000E-\u001F\uFFFE\uFFFF]/g, '');
    var o = '';
    for (var q = 0; q < s.length; q++) {
      var cc = s.charCodeAt(q);
      if (cc >= 0xD800 && cc <= 0xDBFF) {
        var nx = s.charCodeAt(q + 1);
        if (nx >= 0xDC00 && nx <= 0xDFFF) { o += s.charAt(q) + s.charAt(q + 1); q++; }
      } else if (!(cc >= 0xDC00 && cc <= 0xDFFF)) o += s.charAt(q);
    }
    s = o;
    return s;
  }
  function esc(s) {
    return cleanXml(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&apos;');
  }
  function colLetter(i) { // 0-based
    var s = '';
    i += 1;
    while (i > 0) { var m = (i - 1) % 26; s = String.fromCharCode(65 + m) + s; i = Math.floor((i - 1) / 26); }
    return s;
  }
  function sanitizeSheetName(n) {
    var s = isNil(n) ? '' : String(n);
    s = cleanXml(s).replace(/[\[\]:*?\/\\]/g, '');
    s = s.replace(/^'+|'+$/g, '').trim();
    // do not cut a surrogate pair in half
    if (s.length > 31) {
      s = s.slice(0, 31);
      if (/[\uD800-\uDBFF]$/.test(s)) s = s.slice(0, 30);
      s = s.replace(/^'+|'+$/g, '').trim();
    }
    return s || '거래원장';
  }
  function dateSerial(str) {
    var m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(str));
    if (!m) return null;
    var y = +m[1], mo = +m[2], d = +m[3];
    var t = Date.UTC(y, mo - 1, d);
    var chk = new Date(t);
    if (chk.getUTCFullYear() !== y || chk.getUTCMonth() !== mo - 1 || chk.getUTCDate() !== d) return null;
    var serial = Math.round((t - Date.UTC(1899, 11, 30)) / 86400000);
    return serial >= 1 ? serial : null;
  }
  function strCell(ref, s, style) {
    s = cleanXml(s);
    if (s.length > 32767) s = s.slice(0, 32767);
    var sp = /^\s|\s$/.test(s) ? ' xml:space="preserve"' : '';
    return '<c r="' + ref + '" s="' + style + '" t="inlineStr"><is><t' + sp + '>' + esc(s) + '</t></is></c>';
  }
  function numCell(ref, n, style) {
    return '<c r="' + ref + '" s="' + style + '"><v>' + String(n) + '</v></c>';
  }

  // ---------- columns ----------
  // columnSpec: 사진에 인쇄된 열 이름과 순서. key 가 없으면 row.extra[label] 값을 쓴다.
  // 없으면 기본 11열(값이 하나도 없는 수량·단가·금액·세액은 뺌).
  var spec = [], i, r;
  if (opts.columnSpec && opts.columnSpec.length) {
    for (i = 0; i < opts.columnSpec.length; i++) {
      var cs = opts.columnSpec[i] || {};
      var ck = (cs.key && LABELS.hasOwnProperty(cs.key)) ? cs.key : null;
      var cl = hasValue(cs.label) ? String(cs.label) : (ck ? LABELS[ck] : '');
      spec.push({ key: ck, label: cl });
    }
  } else {
    for (i = 0; i < ALL_COLS.length; i++) {
      var k = ALL_COLS[i];
      if (OPTIONAL[k]) {
        var any = false;
        for (r = 0; r < rows.length; r++) { if (rows[r] && !rows[r]._raw && hasValue(rows[r][k])) { any = true; break; } }
        if (!any) continue;
      }
      spec.push({ key: k, label: LABELS[k] });
    }
  }
  var ncol = spec.length;

  var sheetName = sanitizeSheetName(opts.sheetName === undefined ? '거래원장' : opts.sheetName);

  // 숫자처럼 보이는 글자("1,234,000", "-87,450원")는 숫자로
  function asNumber(v) {
    if (typeof v === 'number') return isFinite(v) ? v : null;
    if (typeof v !== 'string') return null;
    var t = v.replace(/[,\s원]/g, '');
    if (!/^-?\d+(\.\d+)?$/.test(t)) return null;
    var n = Number(t);
    return isFinite(n) ? n : null;
  }
  function numKind(key) { return key === 'qty' ? 'qty' : key === 'price' ? 'price' : 'num'; }
  function blankCell(ref, style) { return '<c r="' + ref + '" s="' + style + '"/>'; }  // 값은 없어도 테두리는 그린다
  function valueCell(ref, key, v, mask) {
    if (isNil(v) || v === '' || (typeof v === 'string' && v.trim() === '' && !(key && TEXT_COLS[key]))) return blankCell(ref, xf('text', mask));
    if (key === 'date') {
      var ser = dateSerial(v);
      return ser !== null ? numCell(ref, ser, xf('date', mask)) : strCell(ref, v, xf('text', mask));
    }
    if (key && TEXT_COLS[key]) return strCell(ref, v, xf('text', mask));
    var n = asNumber(v);
    if (n === null) return strCell(ref, v, xf('text', mask));
    return numCell(ref, n, xf(numKind(key), mask));
  }

  // ---------- 행 배치 ----------
  // 제목(있으면) → 머리 글줄들 → 빈 줄 → 열 이름 → 데이터(사진마다 그 뒤에 합계 줄)
  var headerLines = (opts.headerLines || []).filter(function (x) { return hasValue(x); });

  // 표 선 모양. lines 가 없으면 격자(모든 칸).
  var lines0 = opts.lines || null;
  var vLeft = {};  // 왼쪽에 세로선이 있는 열 번호
  var rowRule = 'every', outer = true, headerShaded = true;
  if (lines0) {
    (lines0.vertical || []).forEach(function (c) { c = +c; if (c > 0 && c < ncol) vLeft[c] = 1; });
    rowRule = ({ transaction: 1, every: 1, none: 1 })[lines0.rows] ? lines0.rows : 'transaction';
    outer = lines0.outer !== false;
    headerShaded = !!lines0.headerShaded;
  } else {
    for (i = 1; i < ncol; i++) vLeft[i] = 1;
  }
  function sideMask(col) {
    var m = 0;
    if (vLeft[col] || (outer && col === 0)) m |= L;
    if (outer && col === ncol - 1) m |= R;
    return m;
  }
  function startsTransaction(row) {
    return hasValue(row.date) || hasValue(row.gubun) || hasValue(row.account);
  }
  var lines = [];   // [rowNumber, xml]  (표 선 모양 lines0 과 다른 것: 시트의 줄 목록)
  var merges = [];
  var rn = 1;
  if (hasValue(opts.title)) {
    lines.push([rn, strCell('A' + rn, opts.title, XF_TITLE)]);
    if (ncol > 1) merges.push('A' + rn + ':' + colLetter(ncol - 1) + rn);
    rn++;
  }
  for (i = 0; i < headerLines.length; i++) { lines.push([rn, strCell('A' + rn, headerLines[i], 0)]); rn++; }
  if (rn > 1) rn++;  // 표 위 빈 줄
  var headerRow = rn;
  var hdr = '';
  for (i = 0; i < ncol; i++) {
    var hm = sideMask(i) | B | (outer || lines0 ? T : 0);  // 열 이름 줄은 위아래 선
    hdr += strCell(colLetter(i) + headerRow, spec[i].label, xf(headerShaded ? 'headerS' : 'header', hm));
  }
  lines.push([headerRow, hdr]);
  rn = headerRow + 1;

  for (r = 0; r < rows.length; r++) {
    var row = rows[r] || {};
    var cells = '';
    var isLast = r === rows.length - 1;
    var lineTop = row._raw ? true : rowRule === 'every' ? true : rowRule === 'transaction' ? (r > 0 && startsTransaction(row)) : false;
    for (i = 0; i < ncol; i++) {
      var m = sideMask(i) | (lineTop ? T : 0) | (isLast && outer ? B : 0);
      var ref = colLetter(i) + rn;
      if (row._raw) {
        // 사진 아래쪽 합계 줄 등: 칸 그대로, 굵게
        var rv = i < row._raw.length ? row._raw[i] : null;
        var rnum = (isNil(rv) || rv === '') ? null : asNumber(rv);
        cells += (isNil(rv) || rv === '') ? blankCell(ref, xf('textB', m))
          : rnum === null ? strCell(ref, rv, xf('textB', m)) : numCell(ref, rnum, xf('numB', m));
      } else {
        var key = spec[i].key;
        var v = key ? row[key] : (row.extra ? row.extra[spec[i].label] : null);
        cells += valueCell(ref, key, v, m);
      }
    }
    lines.push([rn, cells]);
    rn++;
  }
  var lastRow = Math.max(headerRow, rn - 1);

  // ---------- sheet xml ----------
  var out = [];
  out.push('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n');
  out.push('<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">');
  out.push('<sheetPr><pageSetUpPr fitToPage="1"/></sheetPr>');  // 인쇄: 가로 방향, 폭을 한 장에 맞춤 (장부 사진처럼)
  out.push('<dimension ref="A1:' + colLetter(ncol - 1) + lastRow + '"/>');
  var top = 'A' + (headerRow + 1);
  out.push('<sheetViews><sheetView workbookViewId="0"><pane ySplit="' + headerRow + '" topLeftCell="' + top + '" activePane="bottomLeft" state="frozen"/><selection pane="bottomLeft" activeCell="' + top + '" sqref="' + top + '"/></sheetView></sheetViews>');
  out.push('<sheetFormatPr defaultRowHeight="13.5"/>');
  out.push('<cols>');
  for (i = 0; i < ncol; i++) {
    var w = spec[i].key ? WIDTHS[spec[i].key] : Math.max(10, Math.min(30, String(spec[i].label).length * 2 + 4));
    out.push('<col min="' + (i + 1) + '" max="' + (i + 1) + '" width="' + w + '" customWidth="1"/>');
  }
  out.push('</cols>');
  out.push('<sheetData>');
  for (i = 0; i < lines.length; i++) out.push('<row r="' + lines[i][0] + '">' + lines[i][1] + '</row>');
  out.push('</sheetData>');
  if (merges.length) {
    out.push('<mergeCells count="' + merges.length + '">');
    for (i = 0; i < merges.length; i++) out.push('<mergeCell ref="' + merges[i] + '"/>');
    out.push('</mergeCells>');
  }
  out.push('<pageMargins left="0.4" right="0.4" top="0.5" bottom="0.5" header="0.3" footer="0.3"/>');
  out.push('<pageSetup paperSize="9" orientation="landscape" fitToWidth="1" fitToHeight="0"/>');
  out.push('</worksheet>');
  var sheetXml = out.join('');

  // ---------- other parts ----------
  var XMLH = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n';
  var contentTypes = XMLH +
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">' +
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>' +
    '<Default Extension="xml" ContentType="application/xml"/>' +
    '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>' +
    '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' +
    '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>' +
    '</Types>';
  var rootRels = XMLH +
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' +
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>' +
    '</Relationships>';
  var workbook = XMLH +
    '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">' +
    '<bookViews><workbookView xWindow="0" yWindow="0" windowWidth="24000" windowHeight="12000"/></bookViews>' +
    '<sheets><sheet name="' + esc(sheetName) + '" sheetId="1" r:id="rId1"/></sheets>' +
    '</workbook>';
  var wbRels = XMLH +
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' +
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>' +
    '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>' +
    '</Relationships>';
  function bordersXml() {
    var side = function (name, on) { return on ? '<' + name + ' style="thin"><color auto="1"/></' + name + '>' : '<' + name + '/>'; };
    var o = '<borders count="16">';
    for (var mk = 0; mk < 16; mk++) o += '<border>' + side('left', mk & L) + side('right', mk & R) + side('top', mk & T) + side('bottom', mk & B) + '<diagonal/></border>';
    return o + '</borders>';
  }
  var styles = XMLH +
    '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">' +
    '<numFmts count="4">' +
    '<numFmt numFmtId="164" formatCode="yyyy-mm-dd"/>' +
    '<numFmt numFmtId="165" formatCode="0.00"/>' +
    '<numFmt numFmtId="166" formatCode="#,##0.0;-#,##0.0"/>' +
    '<numFmt numFmtId="167" formatCode="#,##0;-#,##0"/>' +
    '</numFmts>' +
    '<fonts count="3">' +
    '<font><sz val="10"/><name val="Arial"/><family val="2"/></font>' +
    '<font><b/><sz val="10"/><name val="Arial"/><family val="2"/></font>' +
    '<font><b/><sz val="12"/><name val="Arial"/><family val="2"/></font>' +
    '</fonts>' +
    '<fills count="4">' +
    '<fill><patternFill patternType="none"/></fill>' +
    '<fill><patternFill patternType="gray125"/></fill>' +
    '<fill><patternFill patternType="solid"><fgColor rgb="FFD9D9D9"/><bgColor indexed="64"/></patternFill></fill>' +
    '<fill><patternFill patternType="solid"><fgColor rgb="FFF2F2F2"/><bgColor indexed="64"/></patternFill></fill>' +
    '</fills>' +
    bordersXml() +
    '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>' +
    '<cellXfs count="' + xfList.length + '">' + xfList.join('') + '</cellXfs>' +
    '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>' +
    '</styleSheet>';

  // ---------- zip (STORE) ----------
  var enc = new TextEncoder();
  var crcTable = new Uint32Array(256);
  for (var n2 = 0; n2 < 256; n2++) {
    var c = n2;
    for (var b = 0; b < 8; b++) c = (c & 1) ? (0xEDB88320 ^ (c >>> 1)) : (c >>> 1);
    crcTable[n2] = c >>> 0;
  }
  function crc32(buf) {
    var crc = 0xFFFFFFFF;
    for (var j = 0; j < buf.length; j++) crc = crcTable[(crc ^ buf[j]) & 0xFF] ^ (crc >>> 8);
    return (crc ^ 0xFFFFFFFF) >>> 0;
  }

  var files = [
    ['[Content_Types].xml', contentTypes],
    ['_rels/.rels', rootRels],
    ['xl/workbook.xml', workbook],
    ['xl/_rels/workbook.xml.rels', wbRels],
    ['xl/styles.xml', styles],
    ['xl/worksheets/sheet1.xml', sheetXml]
  ];

  var now = new Date();
  var dosTime = (now.getHours() << 11) | (now.getMinutes() << 5) | (now.getSeconds() >> 1);
  var dosDate = (Math.max(0, now.getFullYear() - 1980) << 9) | ((now.getMonth() + 1) << 5) | now.getDate();

  var entries = [], total = 0;
  for (i = 0; i < files.length; i++) {
    var name = enc.encode(files[i][0]);
    var data = enc.encode(files[i][1]);
    entries.push({ name: name, data: data, crc: crc32(data), offset: total });
    total += 30 + name.length + data.length;
  }
  var cdSize = 0;
  for (i = 0; i < entries.length; i++) cdSize += 46 + entries[i].name.length;
  var buf = new Uint8Array(total + cdSize + 22);
  var dv = new DataView(buf.buffer);
  var p = 0;
  function u16(v) { dv.setUint16(p, v, true); p += 2; }
  function u32(v) { dv.setUint32(p, v >>> 0, true); p += 4; }
  function bytes(a) { buf.set(a, p); p += a.length; }

  for (i = 0; i < entries.length; i++) {
    var e = entries[i];
    u32(0x04034b50); u16(20); u16(0x0800); u16(0); u16(dosTime); u16(dosDate);
    u32(e.crc); u32(e.data.length); u32(e.data.length); u16(e.name.length); u16(0);
    bytes(e.name); bytes(e.data);
  }
  var cdStart = p;
  for (i = 0; i < entries.length; i++) {
    e = entries[i];
    u32(0x02014b50); u16(20); u16(20); u16(0x0800); u16(0); u16(dosTime); u16(dosDate);
    u32(e.crc); u32(e.data.length); u32(e.data.length); u16(e.name.length); u16(0); u16(0);
    u16(0); u16(0); u32(0); u32(e.offset);
    bytes(e.name);
  }
  var cdLen = p - cdStart;
  u32(0x06054b50); u16(0); u16(0); u16(entries.length); u16(entries.length);
  u32(cdLen); u32(cdStart); u16(0);
  return buf;
}
if (typeof module !== 'undefined') module.exports = {buildXlsx};
