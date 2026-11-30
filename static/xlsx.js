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
  var XF = { title: 1, header: 2, text: 3, date: 4, qty: 5, price: 6, num: 7 };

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
  var wanted = (opts.columns && opts.columns.length) ? opts.columns : ALL_COLS;
  var cols = [];
  for (var i = 0; i < wanted.length; i++) {
    var k = wanted[i];
    if (!LABELS.hasOwnProperty(k) || cols.indexOf(k) >= 0) continue;
    if (OPTIONAL[k]) {
      var any = false;
      for (var r = 0; r < rows.length; r++) { if (rows[r] && hasValue(rows[r][k])) { any = true; break; } }
      if (!any) continue;
    }
    cols.push(k);
  }
  if (!cols.length) cols = ['date', 'gubun', 'account', 'desc', 'txn', 'paid', 'balance'];

  var sheetName = sanitizeSheetName(opts.sheetName === undefined ? '거래원장' : opts.sheetName);

  // ---------- sheet xml ----------
  var out = [];
  out.push('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n');
  out.push('<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">');
  var lastRow = 4 + rows.length;
  out.push('<dimension ref="A1:' + colLetter(cols.length - 1) + lastRow + '"/>');
  out.push('<sheetViews><sheetView workbookViewId="0"><pane ySplit="4" topLeftCell="A5" activePane="bottomLeft" state="frozen"/><selection pane="bottomLeft" activeCell="A5" sqref="A5"/></sheetView></sheetViews>');
  out.push('<sheetFormatPr defaultRowHeight="13.5"/>');
  out.push('<cols>');
  for (i = 0; i < cols.length; i++) {
    out.push('<col min="' + (i + 1) + '" max="' + (i + 1) + '" width="' + WIDTHS[cols[i]] + '" customWidth="1"/>');
  }
  out.push('</cols>');
  out.push('<sheetData>');
  if (hasValue(opts.title)) {
    out.push('<row r="1">' + strCell('A1', opts.title, XF.title) + '</row>');
  }
  if (hasValue(opts.period)) {
    out.push('<row r="2">' + strCell('A2', opts.period, 0) + '</row>');
  }
  var hdr = '<row r="4">';
  for (i = 0; i < cols.length; i++) hdr += strCell(colLetter(i) + '4', LABELS[cols[i]], XF.header);
  out.push(hdr + '</row>');

  for (r = 0; r < rows.length; r++) {
    var row = rows[r] || {};
    var rn = 5 + r;
    var cells = '';
    for (i = 0; i < cols.length; i++) {
      var key = cols[i], v = row[key], ref = colLetter(i) + rn;
      if (isNil(v) || v === '') continue;
      if (key === 'date') {
        var ser = dateSerial(v);
        if (ser !== null) cells += numCell(ref, ser, XF.date);
        else cells += strCell(ref, v, XF.text);
      } else if (TEXT_COLS[key]) {
        cells += strCell(ref, v, XF.text);
      } else {
        var n = typeof v === 'number' ? v : Number(v);
        if (typeof v === 'string' && v.trim() === '') continue;
        if (!isFinite(n)) {
          if (typeof v === 'string') cells += strCell(ref, v, XF.text);
          continue;
        }
        cells += numCell(ref, n, key === 'qty' ? XF.qty : key === 'price' ? XF.price : XF.num);
      }
    }
    if (cells) out.push('<row r="' + rn + '">' + cells + '</row>');
  }
  out.push('</sheetData>');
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
    '<fills count="3">' +
    '<fill><patternFill patternType="none"/></fill>' +
    '<fill><patternFill patternType="gray125"/></fill>' +
    '<fill><patternFill patternType="solid"><fgColor rgb="FFD9D9D9"/><bgColor indexed="64"/></patternFill></fill>' +
    '</fills>' +
    '<borders count="2">' +
    '<border><left/><right/><top/><bottom/><diagonal/></border>' +
    '<border><left style="thin"><color auto="1"/></left><right style="thin"><color auto="1"/></right><top style="thin"><color auto="1"/></top><bottom style="thin"><color auto="1"/></bottom><diagonal/></border>' +
    '</borders>' +
    '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>' +
    '<cellXfs count="8">' +
    '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" applyFont="1"/>' +
    '<xf numFmtId="0" fontId="2" fillId="0" borderId="0" xfId="0" applyFont="1"/>' +
    '<xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf>' +
    '<xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyFont="1" applyBorder="1"/>' +
    '<xf numFmtId="164" fontId="0" fillId="0" borderId="1" xfId="0" applyNumberFormat="1" applyFont="1" applyBorder="1"/>' +
    '<xf numFmtId="165" fontId="0" fillId="0" borderId="1" xfId="0" applyNumberFormat="1" applyFont="1" applyBorder="1"/>' +
    '<xf numFmtId="166" fontId="0" fillId="0" borderId="1" xfId="0" applyNumberFormat="1" applyFont="1" applyBorder="1"/>' +
    '<xf numFmtId="167" fontId="0" fillId="0" borderId="1" xfId="0" applyNumberFormat="1" applyFont="1" applyBorder="1"/>' +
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
