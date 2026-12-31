// gjs -m desktop/test_calculator.js
import {calculate, focusMinutes} from './tubes@local/calculator.js';

const cases = [
    ['  2 + 3 * 4 ', '14'], ['= (2 + 3) × 4', '20'], ['-(3.5 ÷ .5)', '-7'],
    ['2^3^2', '512'], ['-2^2', '-4'], ['3^-2', '0.11111111111111'],
    ['19.5 * 25%', '4.875'], ['= -42', '-42'], ['0.1 + 0.2', '0.3'],
    ['1e-3 * 4', '0.004'], ['=1   +   .25', '1.25'], ['-40°F to C', '-40 °C'],
    ['100000000000000 + 1', '100000000000001'],
    ['= 273.15 K in f', '32 °F'], ['−40 C → °F', '-40 °F'], ['32F in C', '0 °C'],
    ['1ft in inches', '12 in'], ['1 inch -> cm', '2.54 cm'], ['10mi to km', '16.09344 km'],
    ['1.5 GiB to MiB', '1536 MiB'], ['1 GB to MB', '1000 MB'], ['1GB->MiB', '953.67431640625 MiB'],
    ['1 lb in ounces', '16 oz'], ['2 hours to seconds', '7200 s'], ['90 km/h in m/s', '25 m/s'],
];
function check(condition, input) {
    if (!condition) throw new Error('Unexpected result for ' + input + ' ' + JSON.stringify(calculate(input)));
}
for (const [input, output] of cases)
    check(calculate(input)?.answer === output, input);
for (const input of ['2048', '7-zip', 'app 1+2', '123abc', '', '1/2/2026 notes', '1+',
    'a'.repeat(5000), '1+2; quit()', '1+globalThis.foo', '1+'.repeat(10000)])
    check(calculate(input) === null, input);
for (const input of ['=1 + (', '=./', '=1 2', '=1+2)', '=1+alert(1)', '=1+2;quit()', '1/0',
    '2^1024', '1/(2^1024)', '1kg to km', '1gb to frogs', '=1e999', '=1e999^-2', '=' + '('.repeat(5000)])
    check(calculate(input)?.problem, input);
check(calculate('= ')?.guide, '=');
for (const [input, minutes] of [['1',1], ['12m',12], ['1H15m',75], ['1 hour 5 min',65],
    ['2 hours',120], ['80 minutes',80], [' 25 mins ',25], ['0h15',15], ['120',120]])
    check(focusMinutes(input) === minutes, input);
for (const input of ['', '5 seconds', '1h 60m', '121', '0', '2h1m', '1.5h', '5+5',
    '5 m; cancel', '-3', 'start', '3'.repeat(10000)])
    check(focusMinutes(input) === null, input);
print('Calculator precedence, conversions, malformed inputs and query limits passed');
