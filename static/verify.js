// 장부 자동 검산 모듈 (의존성 없음). verifyRows(rows) -> {issues, flagged, total}
function verifyRows(rows) {
  function num(v) { return (typeof v === 'number' && isFinite(v)) ? v : null; }
  function fmt(n) {
    var r = Math.round(n), neg = r < 0;
    var s = String(Math.abs(r)).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
    return (neg ? '-' : '') + s;
  }
  function hasDate(r) {
    return r && typeof r.date === 'string' && r.date.trim() !== '';
  }
  if (!Array.isArray(rows)) return { issues: [], flagged: 0, total: 0 };
  var n = rows.length, issues = [], i;
  var R = [];
  for (i = 0; i < n; i++) {
    var r = rows[i];
    if (!r || typeof r !== 'object') r = {};
    R.push({
      start: hasDate(r), gubun: r.gubun,
      qty: num(r.qty), price: num(r.price), amount: num(r.amount), tax: num(r.tax),
      txn: num(r.txn), paid: num(r.paid), balance: num(r.balance)
    });
    issues.push([]);
  }
  function add(idx, fields, msg) { issues[idx].push({ fields: fields, msg: msg }); }

  // 행 단위 검사 (1, 2)
  for (i = 0; i < n; i++) {
    var x = R[i];
    if (x.qty !== null && x.price !== null && x.amount !== null) {
      if (Math.abs(Math.abs(x.qty * x.price) - Math.abs(x.amount)) > 1)
        add(i, ['qty', 'price', 'amount'], '수량×단가가 금액과 다릅니다');
    }
    if (x.amount !== null && x.tax !== null) {
      var sign = x.amount < 0 ? -1 : 1;
      var exp = sign * Math.floor(Math.abs(x.amount) / 10);
      if (Math.abs(x.tax - exp) > 1)
        add(i, ['amount', 'tax'], '세액이 금액의 10%와 다릅니다');
    }
  }

  // 그룹 나누기
  var groups = [], cur = null;
  for (i = 0; i < n; i++) {
    if (R[i].start) { cur = { first: i, idx: [i], pseudo: false }; groups.push(cur); }
    else if (cur) cur.idx.push(i);
    else { cur = { first: i, idx: [i], pseudo: true }; groups.push(cur); }
  }

  var prevBalance = null, altPrev = null; // altPrev: 직전 그룹 잔액이 틀렸을 때 그 그룹의 예상 잔액
  for (var g = 0; g < groups.length; g++) {
    var grp = groups[g];
    if (grp.pseudo) continue;
    var f = grp.first, fr = R[f];
    var sumAmt = 0, sumTax = 0, anyAmt = false;
    for (var k = 0; k < grp.idx.length; k++) {
      var y = R[grp.idx[k]];
      if (y.amount !== null) { anyAmt = true; sumAmt += y.amount; }
      if (y.tax !== null) sumTax += y.tax;
    }
    // 5: 금액 비어 있음
    if (fr.gubun === '입금') {
      if (fr.paid === null) add(f, ['paid'], '금액이 비어 있습니다');
    } else if (fr.gubun === '출고' || fr.gubun === '반입') {
      if (fr.txn === null && !anyAmt) add(f, ['txn'], '금액이 비어 있습니다');
    }
    // 3: 그룹 합계
    if (anyAmt && fr.txn !== null) {
      var total = sumAmt + sumTax;
      var diff = fr.txn - total;
      // 마지막 그룹은 다음 쪽으로 이어질 수 있으므로, 합계가 모자란 경우(줄이 아직 안 나온 경우)는 넘어감
      var partial = (g === groups.length - 1) && (fr.txn >= 0 ? diff > 1 : diff < -1);
      if (Math.abs(diff) > 1 && !partial)
        add(f, ['txn'], '품목 합계(금액+세액) ' + fmt(total) + '원과 거래금액이 다릅니다');
    }
    // 4: 잔액 이어짐
    if (fr.balance !== null) {
      var delta = (fr.txn || 0) - (fr.paid || 0);
      var nextAlt = null;
      if (prevBalance !== null) {
        var e = prevBalance + delta;
        var bad = Math.abs(e - fr.balance) > 1;
        // 직전 그룹 잔액만 틀린 경우: 그 그룹의 예상 잔액에서 이어지면 이번 줄은 정상으로 본다
        if (bad && altPrev !== null && Math.abs(altPrev + delta - fr.balance) <= 1) bad = false;
        if (bad) {
          add(f, ['balance'], '잔액이 앞 줄 잔액과 이어지지 않습니다 (예상 ' + fmt(e) + '원)');
          nextAlt = e;
        }
      }
      altPrev = nextAlt;
      prevBalance = fr.balance;
    }
  }

  var flagged = 0;
  for (i = 0; i < n; i++) if (issues[i].length) flagged++;
  return { issues: issues, flagged: flagged, total: n };
}
if (typeof module !== 'undefined') module.exports = {verifyRows};
