import GLib from 'gi://GLib';
import {worldTime} from './tubes@local/worldTime.js';

const now = GLib.DateTime.new_utc(2027, 1, 2, 23, 59, 33);
function expect(query, answer, date) {
    const result = worldTime(query, now);
    if (result?.answer !== answer || (date && !result.copy.includes(date)))
        throw Error(query + ': ' + JSON.stringify(result));
}
expect('time Tokyo', '08:59 Tokyo', '03 Jan 2027');
expect('time 9am NYC to London', '14:00 London');
expect('time 12am UTC to LA', '16:00 Los Angeles', '01 Jan 2027');
expect('time 12pm UTC to Mumbai', '17:30 Kolkata', '+05:30');
expect('time 2027-03-20 09:30 New York to London', '13:30 London');
expect('time 2027-07-28 21:00 Europe/Paris to UTC', '19:00 UTC');
expect('time São Paulo', '20:59 Sao Paulo');
for (const query of ['time 2027-03-14 02:30 NYC to UTC', 'time 2027-11-07 01:30 NYC to UTC',
    'time 2027-02-29 10 UTC', 'time 25:00 UTC', 'time 00pm UTC','time 3pm ../etc/passwd'])
    if (!worldTime(query, now)?.problem) throw Error(query);
for (const term of ['timer 5m', 'time', 'Time Tracker', 'time ../../etc/passwd', '9 + 4'])
    if (worldTime(term, now)) throw Error(term);
print('PASS: world time, clock changes, dates and literal searches');
