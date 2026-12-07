// 画面のrange/base関数を参照しない、JSTの日付・行集合の期待値。
const fs = require('node:fs');
const path = require('node:path');
const ROOT = path.resolve(process.env.SPOTS_ROOT || path.join(__dirname, '../..'));
const data = JSON.parse(fs.readFileSync(path.join(ROOT, 'spots.json'), 'utf8'));
const schedules = JSON.parse(fs.readFileSync(path.join(ROOT, 'venue-schedules.json'), 'utf8'));
const html = fs.readFileSync(path.join(ROOT, 'index.html'), 'utf8');
const updated = html.match(/最終更新\s+(\d{4}-\d{2}-\d{2})/);
const today = process.env.TEST_DATE || updated?.[1];
if (!today || !/^\d{4}-\d{2}-\d{2}$/.test(today)) throw new Error('最終更新日を取得できません');

function dateNumber(year, month, day) {
  const date = new Date(Date.UTC(year, month - 1, day));
  if (date.getUTCFullYear() !== year || date.getUTCMonth() !== month - 1 || date.getUTCDate() !== day) {
    throw new Error(`invalid date: ${year}-${month}-${day}`);
  }
  return year * 10000 + month * 100 + day;
}

function intervals(period = '', note = '') {
  let year;
  const result = [];
  for (const original of period.split('、')) {
    const part = original.replace(/(^\s*(?:\d{4}年)?\d{1,2}月\d{1,2}日)(?:\([日月火水木金土祝](?:・[日月火水木金土祝])*\)|（[日月火水木金土祝](?:・[日月火水木金土祝])*）)/, '$1');
    const tokens = [...part.replace('1日のみ', '').matchAll(/(?:(\d{4})年)?(?:(\d+)月)?(\d+)日/g)].slice(0, 2);
    const first = tokens[0];
    if (!first || !first[2] || (!first[1] && !year) || part.slice(0, first.index).trim()) return null;
    year = Number(first[1] || year);
    const start = dateNumber(year, Number(first[2]), Number(first[3]));
    if (tokens.length === 1) {
      const tail = part.slice(first.index + first[0].length).trim();
      const hasClockOnly = /^(?:[01]?\d|2[0-3]):[0-5]\d(?:\s*[〜～~]\s*(?:[01]?\d|2[0-3]):[0-5]\d)?$/.test(tail);
      if (!['のみ', '1日のみ'].includes(tail) && !(note.trim() === '1日のみ' && (!tail || hasClockOnly))) return null;
      result.push([start, start]);
    } else if (tokens.length === 2) {
      const last = tokens[1];
      const between = part.slice(first.index + first[0].length, last.index).trim();
      if (!['〜','～','~','・'].includes(between) || part.slice(last.index + last[0].length).trim()) return null;
      let endYear = Number(last[1] || year);
      const endMonth = Number(last[2] || first[2]);
      let end = dateNumber(endYear, endMonth, Number(last[3]));
      if (!last[1] && end < start) end = dateNumber(++endYear, endMonth, Number(last[3]));
      if (end < start) return null;
      result.push(...(between === '・' ? [[start,start],[end,end]] : [[start,end]]));
    } else return null;
  }
  return result;
}

function bounds(period = '', note = '') {
  const ranges = intervals(period, note);
  return ranges ? [Math.min(...ranges.map(r=>r[0])), Math.max(...ranges.map(r=>r[1]))] : null;
}

function confirmedOpen(note = '', date) {
  const day = Number(date.replaceAll('-', ''));
  const weekday = '日月火水木金土'[new Date(date + 'T00:00:00Z').getUTCDay()];
  const flags = /休[館園場業催演映止み]|定休日|非開催|開催なし|除外日/;
  const ending = /(?:休[館園場業催演映止み]|非開催|開催なし)$/;
  for (const text of note.split(/[。；;]/)) {
    const line = text.trim();
    if (!flags.test(line)) continue;
    const dates = /^「?休[館園場業催演映止]日[：:]([^」]+)」?$/.exec(line)
      || /^休[館園場業催演映止]日「([^」]+)」$/.exec(line);
    const unquoted = line.replace(/^「|」$/g, '');
    if (!dates && !ending.test(unquoted)) return false;
    const condition = (dates ? dates[1] : unquoted.replace(ending, '').replace(/施設点検のため$/, '').replace(/は$/, '')).trim()
      .replace(/\([日月火水木金土祝](?:曜(?:日)?)?(?:・[日月火水木金土祝])*\)|（[日月火水木金土祝](?:曜(?:日)?)?(?:・[日月火水木金土祝])*）/g, '')
      .split(/\s*(?:および|及び|と|、)\s*/).join('・');
    const repeat = /^(?:毎週)?([日月火水木金土])曜(?:日)?$/.exec(condition);
    if (repeat) {if (repeat[1] === weekday) return false; continue;}
    const [start, ...remaining] = condition.split('・');
    const first = /^(?:(\d{4})年)?(\d{1,2})月(\d{1,2})日$/.exec(start);
    if (!first || remaining.some(part => !/^\d{1,2}日$/.test(part))) return false;
    try {
      const year = Number(first[1] || date.slice(0, 4)), month = Number(first[2]);
      if ([first[3], ...remaining.map(part => part.slice(0, -1))]
        .map(day => dateNumber(year, month, Number(day))).includes(day)) return false;
    } catch {return false;}
  }
  return true;
}

function phase(row, date) {
  const record = schedules.find(entry => Object.entries(entry.source).every(([key, value]) => row[key] === value));
  const listed = record?.performances.filter(show => show.venue === row.venue);
  const scoped = listed?.length > 0;
  const ranges = scoped
    ? listed.map(({start, end}) => [Number(start.replaceAll('-', '')), Number(end.replaceAll('-', ''))])
    : intervals(row.period, row.period_note);
  if (!ranges) return 'permanent';
  const now = Number(date.replaceAll('-', ''));
  if (ranges.some(([s,e])=>s<=now&&now<=e)) return confirmedOpen(row.period_note, date) ? 'now' : 'unknown';
  const end = Math.max(...ranges.map(r=>r[1]));
  if (now <= end) return 'soon';
  if (scoped) return 'ended';
  const start = Math.min(...ranges.map(r=>r[0]));
  const note = row.period_note || '';
  if (/別途|次回|追加(?:の)?(?:開催|日程|会期|公演|上映)|延長|再(?:開|公演|上映)|日(?:に)?も(?:開催|公演|上映)|(?:開催|公演|上映)予定/.test(note)) return 'unknown';
  const calendar = note.normalize('NFKC')
    .replace(/\([日月火水木金土祝](?:曜(?:日)?)?(?:・[日月火水木金土祝])*\)|（[日月火水木金土祝](?:曜(?:日)?)?(?:・[日月火水木金土祝])*）/g, '')
    .replace(/(?<!\d)(\d{4})[-/](\d{1,2})[-/](\d{1,2})(?!\d)/g, '$1年$2月$3日')
    .replace(/(?<![\d/])(\d{1,2})\s*\/\s*(\d{1,2})(?!\d)/g, '$1月$2日');
  const ticket = /^(?:友の会抽選|先行抽選|一般前売|一般発売|一般販売|チケット発売|事前予約)(?:(?:は|が|[：:])\s*(?:(?:\d{4}年|(?:翌(?:々)?年|再?来年|次の?年|年明け|翌シーズン|来シーズン|[0-9０-９一二三四五六七八九十百数]+\s*年\s*(?:半\s*)?[後先]))\s*(?:の\s*)?)?\d{1,2}\s*月\s*\d{1,2}(?!\d)(?:\s*日)?(?:\s*[〜～~]\s*(?:(?:(?:\d{4}年|(?:翌(?:々)?年|再?来年|次の?年|年明け|翌シーズン|来シーズン|[0-9０-９一二三四五六七八九十百数]+\s*年\s*(?:半\s*)?[後先]))\s*(?:の\s*)?)?\d{1,2}\s*月\s*\d{1,2}(?!\d)(?:\s*日)?|\d{1,2}日))?(?:\s*(?:[01]?\d|2[0-3]):[0-5]\d)?(?:\s*(?:から開始済み|より開始|から開始|締切|開始|終了|から|より|まで))?|\s*\(\s*(?:(?:\d{4}年|(?:翌(?:々)?年|再?来年|次の?年|年明け|翌シーズン|来シーズン|[0-9０-９一二三四五六七八九十百数]+\s*年\s*(?:半\s*)?[後先]))\s*(?:の\s*)?)?\d{1,2}\s*月\s*\d{1,2}(?!\d)(?:\s*日)?(?:\s*[〜～~]\s*(?:(?:(?:\d{4}年|(?:翌(?:々)?年|再?来年|次の?年|年明け|翌シーズン|来シーズン|[0-9０-９一二三四五六七八九十百数]+\s*年\s*(?:半\s*)?[後先]))\s*(?:の\s*)?)?\d{1,2}\s*月\s*\d{1,2}(?!\d)(?:\s*日)?|\d{1,2}日))?(?:\s*(?:[01]?\d|2[0-3]):[0-5]\d)?\s*\)(?:\s*(?:は)?(?:締切|開始|終了))?)$/;
  const hours = /^(?:最終日|(?:\d{4}年\s*)?\d{1,2}\s*月\s*\d{1,2}(?!\d)(?:\s*日)?(?:\s*(?:・|[〜～~―–-]|と)\s*(?:(?:\d{4}年\s*)?\d{1,2}\s*月\s*\d{1,2}(?!\d)(?:\s*日)?|\d{1,2}(?:\s*日)?))*)\s*(?:は|[：:])\s*(?:[01]?\d|2[0-3]):[0-5]\d\s*(?:[〜～~―–-]\s*(?:[01]?\d|2[0-3]):[0-5]\d|開場|閉場|開館|閉館|開園|閉園)$/;
  const typical = /^\s*[」』]?\s*通常(?:[01]?\d|2[0-3]):[0-5]\d\s*[〜～~―–-]\s*(?:[01]?\d|2[0-3]):[0-5]\d\s*\(([^()]*)\)\s*$/;
  const endYear = Math.floor(end / 10000), endMonth = Math.floor(end / 100) % 100;
  const firstYear = Math.floor(start / 10000), firstMonth = Math.floor(start / 100) % 100;
  for (const clause of calendar.split(/[。；;\n]/)) {
    if (clause.split(/[・、,]|\s+\/\s+/).map(part => part.trim()).every(part => ticket.test(part))) continue;
    if (/(?:翌(?:々)?年|再?来年|次の?年|年明け|翌シーズン|来シーズン|[0-9０-９一二三四五六七八九十百数]+\s*年\s*(?:半\s*)?[後先])/.test(clause)) return 'unknown';
    const slotText = typical.exec(clause)?.[1] ?? clause;
    const operatingOnly = slotText.split('、').every(part => hours.test(part.trim()))
      || (/休(?:館|園|場|業|催|演|映|止|室)|定休日/.test(clause) && !/公演|開催|上演|上映|会場|日程|催し|追加|延長|実施|行い|行わ|やり|もあり/.test(clause));
    for (const [, year, month, day, rest] of clause.matchAll(/(?<!\d)(?:(\d{4})年\s*)?(\d{1,2})\s*月\s*(\d{1,2})(?!\d)(?:\s*日)?((?:\s*(?:[・〜～~、,]|および|及び|と)\s*\d{1,2}(?:\s*日)?(?![\d年月/:]))*)/g)) {
      const crossesWithTwoYears = !year && firstYear !== endYear && +month >= firstMonth;
      if (crossesWithTwoYears && !operatingOnly) return 'unknown';
      const y = year ? +year : crossesWithTwoYears ? firstYear : endYear + Number(endMonth >= 11 && +month <= 2);
      try {
        for (const d of [+day, ...(rest.match(/\d+/g) || []).map(Number)]) {
          if (d < +day || dateNumber(y, +month, d) > end) return 'unknown';
        }
      } catch {return 'unknown';}
    }
  }
  return 'ended';
}

function prefecture(area) {
  const match = /^(神奈川県|埼玉県|千葉県|栃木県|群馬県|茨城県|山梨県|静岡県|長野県)/.exec(area);
  return match ? match[0] : '東京都';
}

function select(rows, date, filters = {}) {
  // ハッシュに両方あれば「今やっている」を優先する仕様。
  const soon = filters.soon && !filters.now;
  return rows.map((row, id) => ({row, id})).filter(({row, id}) => {
    const state = phase(row, date);
    const query = (filters.q || '').trim().toLowerCase();
    const haystack = ['name', 'desc', 'area', 'period', 'venue', 'age', 'baby']
      .map(key => row[key] || '').join(' ').toLowerCase();
    return (!filters.g || filters.g === 'すべて' || row.genre === filters.g)
      && (!filters.a || prefecture(row.area) === filters.a)
      && (!query || haystack.includes(query))
      && (!filters.now || state === 'now') && (!soon || state === 'soon')
      && (filters.ended || state !== 'ended')
      && (!filters.rain || row.rain_ok) && (!filters.baby || row.baby_ok)
      && (!filters.fav || filters.fav.has(id));
  }).map(item => item.id);
}

function futureDate(date) {
  if (date < '2026-12-07') return '2026-12-07';
  const [year, month] = date.split('-').map(Number);
  const future = new Date(Date.UTC(year, month, 7));
  return future.toISOString().slice(0, 10);
}

module.exports = {ROOT, data, html, today, bounds, phase, prefecture, select, futureDate};
