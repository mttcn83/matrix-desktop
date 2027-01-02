// Keep city lookup offline and accept only known time zones, never user paths.
import GLib from 'gi://GLib';

let cities;
const key = text => text.normalize('NFKD').replace(/\p{M}/gu, '')
    .toLowerCase().replaceAll('_', ' ').replace(/\s+/g, ' ').trim();
const aliases = {nyc:'America/New_York', la:'America/Los_Angeles', sf:'America/Los_Angeles',
    'san francisco':'America/Los_Angeles', seattle:'America/Los_Angeles', boston:'America/New_York',
    'washington dc':'America/New_York', beijing:'Asia/Shanghai', delhi:'Asia/Kolkata',
    'new delhi':'Asia/Kolkata', mumbai:'Asia/Kolkata', kolkata:'Asia/Kolkata',
    kyiv:'Europe/Kyiv', gmt:'UTC', utc:'UTC'};

function zone(text) {
    const name = key(text);
    if (name === 'local') return {name:'Local', tz:GLib.TimeZone.new_local()};
    if (!cities) {
        cities = new Map();
        for (const id of Intl.supportedValuesOf('timeZone')) {
            const city = key(id.split('/').at(-1));
            cities.set(city, cities.has(city) ? null : id);
            cities.set(key(id), id);
        }
        for (const [alias, id] of Object.entries(aliases)) {
            cities.set(alias, id);
            cities.set(key(id), id);
        }
    }
    const id = cities.get(name);
    if (!id) return null;
    const tz = GLib.TimeZone.new_identifier(id);
    return tz ? {name:id.split('/').at(-1).replaceAll('_',' '), tz} : null;
}

// A wall time may occur twice or never on a clock-change day. Require an
// unambiguous instant instead of silently shifting the requested meeting.
function resolve(tz, wall) {
    const seconds = wall.to_unix();
    const offsets = new Set();
    for (const delta of [-86400, 0, 86400]) {
        const index = tz.find_interval(GLib.TimeType.UNIVERSAL, seconds + delta);
        if (index >= 0) offsets.add(tz.get_offset(index));
    }
    const hits = [];
    for (const offset of offsets) {
        const local = GLib.DateTime.new_from_unix_utc(seconds - offset).to_timezone(tz);
        if (local.get_utc_offset() === offset * 1000000) hits.push(local);
    }
    return hits;
}

export function worldTime(raw, now = null) {
    if (raw.length > 120 || !/^time\s+\S/i.test(raw)) return null;
    const query = key(raw).slice(5);
    const clock = /^(?:(\d{4}-\d{2}-\d{2}) )?(\d{1,2})(?::(\d{2}))? ?(am|pm)? (.+)$/.exec(query);
    const places = (clock ? clock[5] : query).replace(/^(?:in|to) /, '').split(/ (?:to|in) /);
    const error = problem => ({world:true, problem, kind:'World time'});
    if (places.length > 2 || (!clock && places.length !== 1)) return null;
    const dest = zone(places.at(-1));
    const src = zone(places.length === 2 ? places[0] : 'local');
    if (!dest || !src) return clock ? error('Use a city or a zone like Europe/Paris') : null;
    let instant = (now ?? GLib.DateTime.new_now_utc()).to_timezone(src.tz);
    if (clock) {
        const [,date,hour,minute,half] = clock;
        let h = Number(hour);
        const m = Number(minute ?? 0);
        if (m > 59 || h > 23 || (half && (!h || h > 12))) return error('Check the time');
        if (half) h = h % 12 + (half === 'pm' ? 12 : 0);
        const [year, month, day] = (date ?? instant.format('%F')).split('-').map(Number);
        if (!year || !month || month > 12 || !day || day > GLib.Date.get_days_in_month(month, year))
            return error('Check the date');
        const hits = resolve(src.tz, GLib.DateTime.new_utc(year, month, day, h, m, 0));
        if (!hits.length) return error('That local time is skipped by a clock change');
        if (hits.length > 1) return error('That time occurs twice. Use UTC as the source');
        [instant] = hits;
    }
    const end = instant.to_timezone(dest.tz);
    const answer = end.format('%H:%M') + ' ' + dest.name;
    const kind = src.name + ' · ' + instant.format('%a %d %b %H:%M');
    const date = end.format('%a %d %b %Y');
    return {world:true, live:!clock || !clock[1], kind, answer, date,
        copy:answer + ' · ' + date + ' (UTC' + end.format('%:z') + ')'};
}
