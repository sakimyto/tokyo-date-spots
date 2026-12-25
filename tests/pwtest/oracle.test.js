const {runInNewContext} = require('node:vm');
const {test} = require('node:test');
const assert = require('node:assert/strict');
const {bounds, phase, select} = require('./oracle');

test('都県の略称と地名を使ったエリアも都県で絞り込める', () => {
  const {html, prefecture} = require('./oracle');
  const code = html.slice(html.indexOf('var PREFS='), html.indexOf('function esc('));
  for (const [area, expected] of [['千葉・舞浜','千葉県'], ['神奈川・青葉台','神奈川県'],
    ['茨城・守谷','茨城県'], ['東京・初台','東京都'], ['千葉県 野田市','千葉県']]) {
    assert.equal(runInNewContext(code + 'pref(area)', {area}), expected);
    assert.equal(prefecture(area), expected);
  }
});

test('休館・休演・部分営業を含む日程と最終翌日の終了を全日照合する', () => {
  const {html} = require('./oracle');
  const source = html.slice(html.indexOf('function ranges('), html.indexOf('function daysTo('));
  const schedules = JSON.parse(html.split('var venueSchedules=')[1].split(';\n')[0]);
  for (const [title, start, end, closed] of [
    ['カルト・ブランシュ 2026', '2026-12-01', '2026-12-27', ['2026-12-07','2026-12-14','2026-12-21']],
    ['ミュージカル『FOUR MINUTES', '2026-12-07', '2026-12-27', ['2026-12-10','2026-12-16','2026-12-21']],
    ['東京ディズニーシーのお正月2027', '2027-01-01', '2027-01-11', []],
    ['冬のランチ＆ディナービュッフェ', '2026-12-11', '2027-03-11', ['2027-01-18']],
    ['OneCoin映画館', '2027-01-02', '2027-01-14', ['2027-01-04','2027-01-08','2027-01-09','2027-01-10','2027-01-11','2027-01-12']],
    ['殿ヶ谷戸庭園でお正月を祝おう', '2026-12-25', '2027-01-03', ['2026-12-29','2026-12-30','2026-12-31','2027-01-01']],
    ['日本映画と画コンテ', '2027-01-05', '2027-03-21', [
      '2027-01-11','2027-01-18','2027-01-25','2027-02-01','2027-02-08',
      '2027-02-15','2027-02-22','2027-03-01','2027-03-08','2027-03-15',
    ]],
    ['新橋演舞場 初春大歌舞伎', '2027-01-03', '2027-01-27', ['2027-01-07','2027-01-14','2027-01-21']],
    ['ミュージカル『モンティ・パイソンのSPAMALOT』', '2027-01-06', '2027-01-31', ['2027-01-12','2027-01-18','2027-01-25']],
    ['榊原郁恵芸能生活50周年記念公演(明治座)', '2027-01-07', '2027-01-24', ['2027-01-08','2027-01-10','2027-01-18']],
    ['ミュージカル「仮面ライダーガヴ」', '2027-01-08', '2027-01-24', ['2027-01-12','2027-01-19']],
    ['舞台『移民』(東京芸術劇場 シアターイースト)', '2027-01-11', '2027-01-31', ['2027-01-12','2027-01-15','2027-01-19','2027-01-25']],
    ['うたの☆プリンスさまっ♪ THE ANIMATION 15th Anniversary POPUP STORE(池袋PACKS)', '2026-12-05', '2027-01-24', ['2026-12-31','2027-01-01']],
  ]) {
    const row = schedules.find(s => s.source.name.startsWith(title))?.source;
    assert.ok(row, title);
    const check = runInNewContext(source + 'day => [isNow(D[0], day),isEnded(D[0],day),isEnded(D[1],day)]',
      {D: [{...row}, {...row,period_note:row.period_note + '。追加公演あり'}]});
    const d = new Date(start + 'T12:00:00');
    for (; d <= new Date(end + 'T12:00:00'); d.setDate(d.getDate()+1)) {
      const iso = [d.getFullYear(),String(d.getMonth()+1).padStart(2,'0'),String(d.getDate()).padStart(2,'0')].join('-');
      assert.deepEqual([...check(d)], [!closed.includes(iso),false,false], title+iso);
    }
    assert.deepEqual([...check(d)], [false,true,false], title);
  }
});

test('指定上映日・公演日に限り開催中にする', () => {
  const {html} = require('./oracle');
  const schedules = JSON.parse(html.split('var venueSchedules=')[1].split(';\n')[0]);
  const code = html.slice(html.indexOf('function ranges('), html.indexOf('function daysTo('));
  for (const [title, gap, active] of [
    ['京橋映画小劇場', '2026-12-11', '2026-12-13'],
    ['サイレントシネマ・デイズ', '2027-01-18', '2027-01-19'],
    ['新国立劇場 オペラ『フィガロの結婚』', '2026-12-11', '2026-12-12'],
    ['新国立劇場 オペラ『トスカ』', '2027-02-01', '2027-02-02'],
    ['芸劇ブランチコンサート', '2026-12-11', '2027-01-13'],
  ]) {
    const row = schedules.find(s => s.source.name.startsWith(title))?.source;
    assert.ok(row, title);
    for (const [day, expected] of [[gap,false], [active,true]]) {
      assert.equal(runInNewContext(code + 'isNow(D[0],new Date(day+"T12:00:00"))', {D:[{...row}],day}), expected, title+day);
    }
  }
});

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

test('前売・抽選のある実掲載は公式の会場日程を使い、補足変更では終了を保留する', () => {
  const {html} = require('./oracle');
  const schedules = JSON.parse(html.split('var venueSchedules=')[1].split(';\n')[0]);
  const dates = html.slice(html.indexOf('function ranges('), html.indexOf('function daysTo('));
  for (const [prefix, month, day] of [['宝塚歌劇 花組『エリザベート』', 1, 7], ['ふわふわんだーシナモロールパーク', 0, 17]]) {
    const row = schedules.find(({source}) => source.name.startsWith(prefix))?.source;
    assert.ok(row, prefix);
    const fixture = (note) => ({...row, period_note: note});
    const revised = ['', '休演日は月曜、特別ステージは12月25・26日です', '一般前売は翌年3月5日から受付開始です'].map(fixture);
    const result = runInNewContext(dates + `
        [isEnded(D[0],new Date(2027,month,day,12)),
         isEnded(D[0],new Date(2027,month,day+1,12)),
         ...D.slice(1).map(row => isEnded(row,new Date(2027,month,day+1,12)))].join(',');
      `, {D:[{...row},...revised],month,day});
    assert.equal(result, 'false,true,false,false,false', prefix);
  }
});

test('掲載の年末年始・通常と臨時の開閉時刻は会期を延ばさない', () => {
  const {html} = require('./oracle');
  const dates = html.slice(html.indexOf('function ranges('), html.indexOf('function daysTo('));
  const row = {period:'2026年12月29日〜2027年1月18日',
    period_note:'「2027年1月1日(祝・金)、2日(土)は休業。」通常11:00〜20:00(12/29・30は10:30開場、12/31は18:00閉場、1/3は19:00閉場、1/11・1/17は19:30閉場、最終日は17:00閉場)'};
  assert.equal(runInNewContext(dates + 'isEnded(D[0], new Date(2027,0,19,12))', {D:[{...row}]}), true);
});

test('東京一覧のバレエは掲載URLが変われば終了を保留する', () => {
  const {html} = require('./oracle');
  const schedules = JSON.parse(html.split('var venueSchedules=')[1].split(';\n')[0]);
  const row = schedules.find(({source}) => source.name.startsWith('チャイコフスキー・バレエ劇場'))?.source;
  assert.ok(row);
  const calendar = html.slice(html.indexOf('function ranges('), html.indexOf('function daysTo('));
  const check = source => runInNewContext(
    source + 'D.map(d => isEnded(d,new Date(2027,0,4,12))).join(",")',
    {D:[{...row}, {...row, url: row.url + '?changed=1'}]},
  );
  assert.equal(check(calendar), 'true,false');
  const mutant = calendar.replace("'venue','url','period'", "'venue','period'");
  assert.notEqual(mutant, calendar);
  assert.equal(check(mutant), 'true,true', '掲載URLを照合しない変種を検出する');
});

test('カードは掲載会場の延長期限と元の会期を併記し、照合が古ければ延長しない', () => {
  const {html} = require('./oracle');
  const code = html.slice(html.indexOf('function favKey('),html.indexOf('var st=')) +
    html.slice(html.indexOf('function mapUrl('),html.indexOf('var cur='));
  const schedules = JSON.parse(html.split('var venueSchedules=')[1].split(';\n')[0]);
  const row = schedules.find(s => s.source.name.startsWith('パセラリゾーツ×')).source;
  const render = runInNewContext(code + 'date => D.map(d=>card(d,date))',
    {D:[{...row},{...row,venue:'モンハン酒場'}], favs:{}});
  for (const day of ['2026-12-11','2027-01-31','2027-02-01']) {
    const [actual, stale] = render(new Date(day+'T12:00:00'));
    assert.ok(actual.includes(row.period));
    assert.match(actual, /掲載会場は2027年1月31日まで延長/);
    assert.ok(actual.includes(day==='2027-02-01'?'class="end"':'class="now"'));
    assert.doesNotMatch(stale, /まで延長/);
  }
});
