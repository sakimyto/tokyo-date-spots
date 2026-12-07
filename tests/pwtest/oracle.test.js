const {runInNewContext} = require('node:vm');
const {test} = require('node:test');
const assert = require('node:assert/strict');
const {bounds, phase, select} = require('./oracle');

test('会期の代表・境界・不正形式と年越し', () => {
  for (const text of ['', '未定', '11月13日〜14日', '2026年11月13日公開', '2026年11月13日開業']) {
    assert.equal(bounds(text), null, text);
  }
  assert.deepEqual(bounds('2026年11月13日(金) 1日のみ'), [20261113, 20261113]);
  assert.deepEqual(bounds('2026年11月13日〜15日'), [20261113, 20261115]);
  assert.deepEqual(bounds('2026年11月13日・14日'), [20261113, 20261114]);
  assert.deepEqual(bounds('2026年12月31日〜1月1日'), [20261231, 20270101]);
  assert.deepEqual(bounds('2026年12月31日〜2027年1月1日'), [20261231, 20270101]);
  assert.throws(() => bounds('2026年11月32日 1日のみ'), /invalid date/);
  const row = {period: '2026年11月13日〜14日'};
  assert.equal(phase(row, '2026-11-12'), 'soon');
  assert.equal(phase(row, '2026-11-13'), 'now');
  assert.equal(phase(row, '2026-11-14'), 'now');
  assert.equal(phase(row, '2026-11-15'), 'ended');
});

test('全64状態でフィルタの不変条件を列挙し、壊れた変種を検出', () => {
  const rows = ['permanent', 'soon', 'now', 'ended'].flatMap(state =>
    [false, true].flatMap(rain_ok => [false, true].map(baby_ok => ({
      genre: 'test', name: state, area: '神奈川県', desc: '', rain_ok, baby_ok,
      period: {permanent: '', soon: '2026年11月14日 1日のみ',
        now: '2026年11月13日 1日のみ', ended: '2026年11月12日 1日のみ'}[state],
    }))));
  for (let mask = 0; mask < 64; mask++) {
    const filters = Object.fromEntries(['rain', 'baby', 'now', 'soon', 'ended', 'fav']
      .map((name, bit) => [name, name === 'fav' && (mask & (1 << bit))
        ? new Set(rows.map((_, id) => id).filter(id => id % 2 === 0)) : Boolean(mask & (1 << bit))]));
    const got = select(rows, '2026-11-13', filters);
    const want = rows.map((row, id) => ({row, id})).filter(({row, id}) =>
      (!filters.rain || row.rain_ok) && (!filters.baby || row.baby_ok)
      && (filters.now ? row.name === 'now' : !filters.soon || row.name === 'soon')
      && (filters.ended || row.name !== 'ended')
      && (!filters.fav || filters.fav.has(id))).map(({id}) => id);
    assert.deepEqual(got, want, `mask=${mask}`);
  }
  const endedVisible = select(rows, '2026-11-13', {ended: true});
  assert.throws(() => assert.deepEqual(endedVisible, select(rows, '2026-11-13')), assert.AssertionError);
  assert.throws(() => assert.deepEqual(
    select(rows, '2026-11-13', {soon: true}),
    select(rows, '2026-11-13', {now: true, soon: true})), assert.AssertionError);
});

// 日付と期待値は公式会期から手で固定し、解析器から導出しない。
test('分離会期・休催日・period_noteの単日境界', () => {
  const market = {period: '2026年12月19日〜21日、12月23日〜25日'};
  for (const [day, want] of [['2026-12-18','soon'],['2026-12-19','now'],
    ['2026-12-21','now'],['2026-12-22','soon'],['2026-12-23','now'],
    ['2026-12-24','now'],['2026-12-25','now'],['2026-12-26','ended']]) {
    assert.equal(phase(market,day),want,day);
  }
  const sunrise = {period:'2027年1月1日(金・祝) 5:30〜7:30',period_note:'1日のみ'};
  for (const [day,want] of [['2026-12-31','soon'],['2027-01-01','now'],['2027-01-02','ended']])
    assert.equal(phase(sunrise,day),want,day);
});

test('休業日の正例と反例を開催中判定で区別する', () => {
  const period = '2026年12月29日〜2027年1月18日';
  for (const [period_note, date, expected] of [
    ['2027年1月1日・2日は休業。一部日時指定制', '2027-01-01', 'unknown'],
    ['2027年1月1日・2日は休業。一部日時指定制', '2027-01-02', 'unknown'],
    ['2027年1月1日・2日は休業。一部日時指定制', '2027-01-03', 'now'],
    ['毎週月曜休館', '2027-01-04', 'unknown'],
    ['毎週月曜休館', '2027-01-05', 'now'],
    ['月曜休館（祝日は翌平日）', '2027-01-05', 'unknown'],
    ['12月31日・1月1日は休業', '2027-01-05', 'unknown'],
    ['2月30日は休業', '2027-01-05', 'unknown'],
    ['日により営業時間変更の場合あり', '2027-01-05', 'now'],
    ['毎週月曜休館', '2026-12-28', 'soon'],
    ['毎週月曜休館', '2027-01-19', 'ended'],
  ]) assert.equal(phase({period, period_note}, date), expected, period_note + ' / ' + date);
});

test('公開テンプレートの休業日ガードを無効にすると閉業日に開催中になる', () => {
  const fs = require('node:fs');
  const path = require('node:path');
  const tpl = fs.readFileSync(path.join(__dirname, '../../tpl.html'), 'utf8');
  const actual = tpl.slice(tpl.indexOf('function opensOn('), tpl.indexOf('function isSoon('));
  const prefix = 'const active={period_note:"毎週月曜休館", _rs:[[new Date(2026,10,28),new Date(2026,11,4)]]};';
  const call = 'isNow(active, new Date(2026,10,30,12))';
  const guard = '&&opensOn(d.period_note,t)';
  assert.match(actual, /opensOn\(d\.period_note,t\)/);
  assert.equal(runInNewContext(actual + prefix + call), false);
  assert.equal(runInNewContext(actual + prefix + 'isNow(active,new Date(2026,11,1,12))'), true);
  assert.equal(runInNewContext(actual.replace(guard, '') + prefix + call), true);
});

test('明記された休映日・休館日だけを開催中から外す', () => {
  const fs = require('node:fs');
  const path = require('node:path');
  const tpl = fs.readFileSync(path.join(__dirname, '../../tpl.html'), 'utf8');
  const actual = tpl.slice(tpl.indexOf('function opensOn('), tpl.indexOf('var tokyoCalendar='));
  const calendar = [
    ['2026年12月15日〜2026年12月27日', '休映日「12月21日(月)」。上映時間は公式PDFで案内(未確認)',
      [['2026-12-21', false], ['2026-12-22', true]]],
    ['2027年2月5日〜2027年2月21日', '「休館日：2月8日（月曜日）および15日（月曜日）」',
      [['2027-02-07', true], ['2027-02-08', false], ['2027-02-09', true], ['2027-02-15', false], ['2027-02-16', true]]],
    ['2026年12月29日〜2027年1月18日', '「2027年1月1日(祝・金)、2日(土)は休業。」通常11:00〜20:00',
      [['2026-12-29', true], ['2027-01-01', false], ['2027-01-02', false], ['2027-01-03', true]]],
    ['2026年11月28日〜2027年2月14日', '「2027年1月13日(水)は施設点検のため休場」。天候などで開催日や時間が変わる場合あり',
      [['2026-12-04', true], ['2027-01-13', false], ['2027-01-14', true]]],
  ];
  for (const [period, note, days] of calendar) {
    for (const [day, isOpen] of days) {
      const [y, m, d] = day.split('-').map(Number);
      assert.equal(runInNewContext(actual + 'opensOn(note, new Date(y,m-1,d,12))', {note, y, m, d}), isOpen, day);
      assert.equal(phase({period, period_note: note}, day), isOpen ? 'now' : 'unknown');
    }
  }
});

test('曜日以外の開始日注記や公開日は終了判定に使わない', () => {
  const fs = require('node:fs');
  const path = require('node:path');
  const tpl = fs.readFileSync(path.join(__dirname, '../../tpl.html'), 'utf8');
  const actual = tpl.slice(tpl.indexOf('function ranges('), tpl.indexOf('var venueSchedules='));
  for (const [period, note] of [
    ['2026年11月1日(別途12月26日〜12月31日も開催)〜2026年11月29日', ''],
    ['2026年11月30日公開', '1日のみ'],
    ['2026年11月30日開業', '配布は1日のみ'],
  ]) {
    assert.equal(runInNewContext(actual + 'ranges(period, note)', {period, note}), null);
    assert.equal(phase({period, period_note: note}, '2026-12-04'), 'permanent');
  }
});

test('未対応の会期末尾条件を開催中にも終了にも使わない', () => {
  const period = '2026年11月1日〜2026年11月29日 月曜休館';
  for (const date of ['2026-11-06', '2026-11-30'])
    assert.equal(phase({period, period_note:''}, date), 'permanent');
});

test('補足に会期後の日付があれば通常一覧に残す', () => {
  const fs = require('node:fs');
  const path = require('node:path');
  const tpl = fs.readFileSync(path.join(__dirname, '../../tpl.html'), 'utf8');
  const start = tpl.includes('function noteMayExtend(') ? tpl.indexOf('function noteMayExtend(') : tpl.indexOf('function isEnded(');
  const actual = tpl.slice(start, tpl.indexOf('function daysTo('));
  const period = '2026年11月1日〜2026年11月29日';
  for (const note of ['12月26日・27日は同会場で開催', '12月26日・27日の公演あり', '11月25日〜30日', '2026-12-26']) {
    const item = '{_r:[new Date(2026,10,1),new Date(2026,10,29,23,59)],period_note:note}';
    assert.equal(runInNewContext(actual + 'isEnded(' + item + ', new Date(2026,11,26,12))', {note}), false, note);
    assert.equal(phase({period, period_note:note}, '2026-12-26'), 'unknown', note);
  }
  const short = '11/29〜30に公演あり';
  const yearEnd = {period: '2026年12月29日〜2027年1月18日', period_note: '12/29・30は10:30開場、12/31は18:00閉場'};
  assert.equal(runInNewContext(actual + 'isEnded({_r:[new Date(2026,10,1),new Date(2026,10,29,23,59)],period_note:short},new Date(2026,10,30,12))', {short}), false);
  assert.equal(phase({period, period_note:short}, '2026-11-30'), 'unknown');
  for (const note of ['11月29日（日）および30日（月）開催', '11月29日(日)、30日(月)公演']) {
    assert.equal(runInNewContext(actual + 'isEnded({_r:[new Date(2026,10,1),new Date(2026,10,29,23,59)],period_note:note},new Date(2026,10,30,12))', {note}), false);
    assert.equal(phase({period, period_note:note}, '2026-11-30'), 'unknown');
  }
  assert.equal(runInNewContext(actual + 'isEnded({_r:[new Date(2026,11,29),new Date(2027,0,18,23,59)],period_note:note},new Date(2027,0,19,12))', {note:yearEnd.period_note}), true);
  assert.equal(phase(yearEnd, '2027-01-19'), 'ended');
});

test('両第九は掲載会場の最終日まで表示し、別会場の日程では延ばさない', () => {
  const {html} = require('./oracle');
  const schedules = JSON.parse(html.split('var venueSchedules=')[1].split(';\n')[0]);
  const dates = html.slice(html.indexOf('function ranges('), html.indexOf('function daysTo('));
  for (const [prefix, last] of [['都響スペシャル「第九」', 25], ['東京フィル ベートーヴェン『第九』', 13]]) {
    const row = schedules.find(({source}) => source.name.startsWith(prefix))?.source;
    assert.ok(row, prefix);
    function status(source) {
      return runInNewContext(source + `
        const listed = D[0], revised = D[1], alias = D[2];
        const noon = day => new Date(2026,11,day,12);
        [
          isNow(listed,noon(last)), isEnded(listed,noon(last)), isEnded(listed,noon(last+1)),
          isEnded(listed,new Date(2027,0,8,12)), isEnded(revised,noon(last+1)),
          isEnded(alias,new Date(2026,10,30,12))
        ].join(',');
      `, {last, D: [
        {...row},
        {...row, period_note: row.period_note + '。12月31日にも同会場で公演'},
        {...row, venue: '東京芸術劇場（コンサートホール）', period: '2026年11月1日〜29日',
          period_note: '11月30日（月）コンサートホールでも公演'},
      ]});
    }
    const expected = 'true,false,true,true,false,false';
    assert.equal(status(dates), expected, prefix);
    assert.notEqual(status(dates.replace('var verified=listedVenueRanges(d);','var verified=null;')), expected);
  }
});

test('年をまたぐ公演で前売日・抽選日を追加公演にしない', () => {
  const {html} = require('./oracle');
  const dates = html.slice(html.indexOf('function ranges('), html.indexOf('function daysTo('));
  const row = {
    period: '2026年12月19日〜2027年2月7日',
    period_note: '友の会抽選は10/27 23:00締切・一般前売は11/15 10:00',
  };
  const extras = ['', '。3/6は同会場で公演', '・3/6は同会場で公演', '、翌年10/27は同会場で公演', '。翌年12/25は同会場で公演',
    '。翌年の公演は12/25に同会場で行います', '。来年の公演です。12/25は同会場です',
    '。1年後の12/25に同会場で公演します', '。同会場での別日程は12/25です', '。同会場での公演は12月25・26日です',
    '。同会場での公演は１２月２５日です'];
  for (const extra of extras) {
    const fixture = {...row, period_note: row.period_note + extra};
    assert.equal(runInNewContext(dates + 'isEnded(D[0], new Date(2027,1,7,12))', {D: [{...fixture}]}), false);
    assert.equal(runInNewContext(dates + 'isEnded(D[0], new Date(2027,1,8,12))', {D: [{...fixture}]}), !extra, extra);
    assert.equal(phase(fixture, '2027-02-08'), extra ? 'unknown' : 'ended', extra);
    if (!extra) {
      const broken = dates.replace("return ticket.test(part.trim());", "return false;");
      assert.notEqual(broken, dates);
      assert.equal(runInNewContext(broken + 'isEnded(D[0], new Date(2027,1,8,12))', {D: [{...fixture}]}), false);
    }
  }
});

test('括弧付きの抽選期間は開催日でないが翌年公演は保留する', () => {
  const {html} = require('./oracle');
  const dates = html.slice(html.indexOf('function ranges('), html.indexOf('function daysTo('));
  const row = {period: '2026年11月20日〜2027年1月17日',
    period_note: '先行抽選(9/17〜9/27)は終了。一般販売は公式で確認'};
  const cases = [
    ['', true], ['。先行抽選（3/1〜3/3）', true], ['。一般前売は翌年1/15 10:00', true],
    ['。一般前売は翌年3月5日から', true], ['。先行抽選（3/1〜3/3）、一般前売は3/5 10:00', true],
    ['。翌年11/25は同会場で公演', false], ['。翌年の公演は11/25に同会場で行います', false],
    ['。1年後の11/25に同会場で公演します', false], ['。同会場での別日程は11/25です', false],
  ];
  for (const [extra, ended] of cases) {
    const fixture = {...row, period_note:row.period_note + extra};
    assert.equal(runInNewContext(dates + 'isEnded(D[0], new Date(2027,0,18,12))', {D:[{...fixture}]}), ended, extra);
    assert.equal(phase(fixture, '2027-01-18'), ended ? 'ended' : 'unknown', extra);
  }
});

test('掲載の年末年始・通常と臨時の開閉時刻は会期を延ばさない', () => {
  const {html} = require('./oracle');
  const dates = html.slice(html.indexOf('function ranges('), html.indexOf('function daysTo('));
  const row = {period:'2026年12月29日〜2027年1月18日',
    period_note:'「2027年1月1日(祝・金)、2日(土)は休業。」通常11:00〜20:00(12/29・30は10:30開場、12/31は18:00閉場、1/3は19:00閉場、1/11・1/17は19:30閉場、最終日は17:00閉場)'};
  assert.equal(phase(row, '2027-01-19'), 'ended');
  assert.equal(runInNewContext(dates + 'isEnded(D[0], new Date(2027,0,19,12))', {D:[{...row}]}), true);
});
