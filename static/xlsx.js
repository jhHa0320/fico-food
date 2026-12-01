/* Dependency-free .xlsx (OOXML) builder. Plain script: defines global buildXlsx(rows, opts) -> Uint8Array. */
function buildXlsx(rows, opts) {
  'use strict';
  rows = rows || [];
  opts = opts || {};

  var ALL_COLS = ['date', 'gubun', 'account', 'desc', 'qty', 'price', 'amount', 'tax', 'txn', 'paid', 'balance', 'note'];
  var LABELS = { date: '날짜', gubun: '구분', account: '계정과목', desc: '적요', qty: '수량', price: '단가', amount: '금액', tax: '세액', txn: '거래금액', paid: '결제액', balance: '잔액', note: '검산' };
  var WIDTHS = { date: 12, gubun: 7, account: 10, desc: 40, qty: 8, price: 12, amount: 13, tax: 11, txn: 13, paid: 13, balance: 13, note: 36 };
  var TEXT_COLS = { gubun: 1, account: 1, desc: 1, note: 1 };
  var OPTIONAL = { qty: 1, price: 1, amount: 1, tax: 1, note: 1 };
  // cellXfs indices (see styles.xml below)
  var XF = { title: 1, header: 2, text: 3, date: 4, qty: 5, price: 6, num: 7, titleC: 8, textB: 9, numB: 10 };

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
  // columnSpec: [{label, key}] 사진에 인쇄된 열 이름과 순서. key 가 없으면 row.extra[label] 값을 쓴다.
  // 없으면 예전 방식(opts.columns 또는 기본 열, 빈 선택 열은 뺌). 검산(note) 열은 넣지 않는다.
  var spec = [];
  if (opts.columnSpec && opts.columnSpec.length) {
    for (var i = 0; i < opts.columnSpec.length; i++) {
      var cs = opts.columnSpec[i] || {};
      var ck = (cs.key && LABELS.hasOwnProperty(cs.key) && cs.key !== 'note') ? cs.key : null;
      var cl = hasValue(cs.label) ? String(cs.label) : (ck ? LABELS[ck] : '');
      spec.push({ key: ck, label: cl });
    }
  } else {
    var wanted = (opts.columns && opts.columns.length) ? opts.columns : ALL_COLS;
    for (i = 0; i < wanted.length; i++) {
      var k = wanted[i];
      if (!LABELS.hasOwnProperty(k) || k === 'note') continue;
      var dup = false;
      for (var d = 0; d < spec.length; d++) if (spec[d].key === k) dup = true;
      if (dup) continue;
      if (OPTIONAL[k]) {
        var any = false;
        for (var r = 0; r < rows.length; r++) { if (rows[r] && !rows[r]._raw && hasValue(rows[r][k])) { any = true; break; } }
        if (!any) continue;
      }
      spec.push({ key: k, label: LABELS[k] });
    }
    if (!spec.length) {
      var dflt = ['date', 'gubun', 'account', 'desc', 'txn', 'paid', 'balance'];
      for (i = 0; i < dflt.length; i++) spec.push({ key: dflt[i], label: LABELS[dflt[i]] });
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
  function numStyle(key) { return key === 'qty' ? XF.qty : key === 'price' ? XF.price : XF.num; }
  function valueCell(ref, key, v, textStyle) {
    if (isNil(v) || v === '') return '';
    if (key === 'date') {
      var ser = dateSerial(v);
      return ser !== null ? numCell(ref, ser, XF.date) : strCell(ref, v, textStyle);
    }
    if (key && TEXT_COLS[key]) return strCell(ref, v, textStyle);
    if (typeof v === 'string' && v.trim() === '') return '';
    var n = asNumber(v);
    if (n === null) return strCell(ref, v, textStyle);
    return numCell(ref, n, numStyle(key));
  }

  // ---------- 행 배치 ----------
  // 예전 방식(머리 줄·열 지정 없음): 1행 제목, 2행 기간, 4행 열 이름, 5행부터 데이터
  // 사진 방식: 제목(있으면) → 머리 줄들 → 빈 줄 → 열 이름 → 데이터(사진마다 그 뒤에 합계 줄)
  var headerLines = (opts.headerLines || []).filter(function (x) { return hasValue(x); });
  var legacy = !(opts.columnSpec && opts.columnSpec.length) && !opts.headerLines;
  var lines = [];   // [rowNumber, xml]
  var merges = [];
  var rn = 1;
  if (legacy) {
    if (hasValue(opts.title)) lines.push([1, strCell('A1', opts.title, XF.title)]);
    if (hasValue(opts.period)) lines.push([2, strCell('A2', opts.period, 0)]);
    rn = 4;
  } else {
    if (hasValue(opts.title)) {
      lines.push([rn, strCell('A' + rn, opts.title, XF.titleC)]);
      if (ncol > 1) merges.push('A' + rn + ':' + colLetter(ncol - 1) + rn);
      rn++;
    }
    for (i = 0; i < headerLines.length; i++) { lines.push([rn, strCell('A' + rn, headerLines[i], 0)]); rn++; }
    if (rn > 1) rn++;  // 표 위 빈 줄
  }
  var headerRow = rn;
  var hdr = '';
  for (i = 0; i < ncol; i++) hdr += strCell(colLetter(i) + headerRow, spec[i].label, XF.header);
  lines.push([headerRow, hdr]);
  rn = headerRow + 1;

  for (r = 0; r < rows.length; r++) {
    var row = rows[r] || {};
    var cells = '';
    if (row._raw) {
      // 사진 아래쪽 합계 줄 등: 칸 그대로
      for (i = 0; i < ncol && i < row._raw.length; i++) {
        var rv = row._raw[i];
        if (isNil(rv) || rv === '') continue;
        var rnum = asNumber(rv);
        cells += rnum === null ? strCell(colLetter(i) + rn, rv, XF.textB) : numCell(colLetter(i) + rn, rnum, XF.numB);
      }
    } else {
      for (i = 0; i < ncol; i++) {
        var key = spec[i].key;
        var v = key ? row[key] : (row.extra ? row.extra[spec[i].label] : null);
        cells += valueCell(colLetter(i) + rn, key, v, XF.text);
      }
    }
    if (cells) lines.push([rn, cells]);
    rn++;
  }
  var lastRow = Math.max(headerRow, rn - 1);

  // ---------- sheet xml ----------
  var out = [];
  out.push('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n');
  out.push('<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">');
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
  out.push('<pageMargins left="0.7" right="0.7" top="0.75" bottom="0.75" header="0.3" footer="0.3"/>');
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
    '<borders count="2">' +
    '<border><left/><right/><top/><bottom/><diagonal/></border>' +
    '<border><left style="thin"><color auto="1"/></left><right style="thin"><color auto="1"/></right><top style="thin"><color auto="1"/></top><bottom style="thin"><color auto="1"/></bottom><diagonal/></border>' +
    '</borders>' +
    '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>' +
    '<cellXfs count="11">' +
    '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" applyFont="1"/>' +
    '<xf numFmtId="0" fontId="2" fillId="0" borderId="0" xfId="0" applyFont="1"/>' +
    '<xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf>' +
    '<xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyFont="1" applyBorder="1"/>' +
    '<xf numFmtId="164" fontId="0" fillId="0" borderId="1" xfId="0" applyNumberFormat="1" applyFont="1" applyBorder="1"/>' +
    '<xf numFmtId="165" fontId="0" fillId="0" borderId="1" xfId="0" applyNumberFormat="1" applyFont="1" applyBorder="1"/>' +
    '<xf numFmtId="166" fontId="0" fillId="0" borderId="1" xfId="0" applyNumberFormat="1" applyFont="1" applyBorder="1"/>' +
    '<xf numFmtId="167" fontId="0" fillId="0" borderId="1" xfId="0" applyNumberFormat="1" applyFont="1" applyBorder="1"/>' +
    '<xf numFmtId="0" fontId="2" fillId="0" borderId="0" xfId="0" applyFont="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf>' +
    '<xf numFmtId="0" fontId="1" fillId="3" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1"/>' +
    '<xf numFmtId="167" fontId="1" fillId="3" borderId="1" xfId="0" applyNumberFormat="1" applyFont="1" applyFill="1" applyBorder="1"/>' +
    '</cellXfs>' +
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
