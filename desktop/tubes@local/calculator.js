// Pure, bounded input. Never hand launcher text to a JS engine or a shell.
// The island's focus control accepts whole minutes between 1 and 120.
export function focusMinutes(input) {
    if (input.length > 48) return null;
    const duration = /^(?:(\d{1,2})\s*(?:h|hrs?|hours?))?(?:\s*(\d{1,3})(?:\s*(?:m|mins?|minutes?))?)?$/i.exec(input.trim());
    if (!duration) return null;
    const hours = Number(duration[1] ?? 0);
    const minutes = Number(duration[2] ?? 0);
    if (duration[1] && minutes >= 60) return null;
    const total = hours * 60 + minutes;
    return total >= 1 && total <= 120 ? total : null;
}

const units = new Map();
function unit(group, label, scale, aliases = '', offset = 0) {
    for (const name of [label, ...aliases.split(' ').filter(Boolean)])
        units.set(name.toLowerCase(), {group, label, scale, offset});
}

unit('length', 'mm', .001);
unit('length', 'cm', .01, 'centimeter centimeters');
unit('length', 'm', 1, 'meter meters metre metres');
unit('length', 'km', 1000, 'kilometer kilometers kilometre kilometres');
unit('length', 'in', .0254, 'inch inches');
unit('length', 'ft', .3048, 'foot feet');
unit('length', 'yd', .9144, 'yard yards');
unit('length', 'mi', 1609.344, 'mile miles');
unit('mass', 'mg', .001);
unit('mass', 'g', 1, 'gram grams');
unit('mass', 'kg', 1000, 'kilogram kilograms');
unit('mass', 'oz', 28.349523125, 'ounce ounces');
unit('mass', 'lb', 453.59237, 'lbs pound pounds');
unit('duration', 'ms', .001, 'millisecond milliseconds');
unit('duration', 's', 1, 'sec secs second seconds');
unit('duration', 'min', 60, 'mins minute minutes');
unit('duration', 'h', 3600, 'hr hrs hour hours');
unit('duration', 'd', 86400, 'day days');
unit('speed', 'm/s', 1);
unit('speed', 'km/h', 1 / 3.6, 'kmh kph');
unit('speed', 'mph', .44704);
unit('temperature', '°C', 1, 'c celsius');
unit('temperature', '°F', 5 / 9, 'f fahrenheit', 32);
unit('temperature', 'K', 1, 'kelvin', 273.15);
unit('storage', 'B', 1, 'byte bytes');
for (const [i, letter] of [...'KMGT'].entries()) {
    unit('storage', letter + 'B', 1000 ** (i + 1));
    unit('storage', letter + 'iB', 1024 ** (i + 1));
}

function finite(value) {
    if (!Number.isFinite(value)) throw new RangeError('Outside the supported range');
    return value;
}

function number(value) {
    // Keep display and clipboard identical. Trim binary floating-point noise.
    return String(Number.isSafeInteger(value) ? value : Number(finite(value).toPrecision(14)));
}

function convert(match) {
    const [, amount, source, target] = match;
    const from = units.get(source.toLowerCase());
    const to = units.get(target.toLowerCase());
    if (!from && !to) return null;
    if (!from || !to) return {problem: 'Unknown unit'};
    if (from.group !== to.group) return {problem: 'Choose units of the same kind'};
    const base = (Number(amount) - from.offset) * from.scale;
    let value = base / to.scale + to.offset;
    if (to.offset && Math.abs(value) < 1e-12) value = 0;
    return {answer: number(value) + ' ' + to.label, kind: 'Conversion'};
}

// Recursive descent with postfix percentages and right-associative powers.
// A length cap also bounds the depth of nested parentheses and unary signs.
function arithmetic(text) {
    const pattern = /\s*(\d+(?:\.\d*)?(?:e[+-]?\d+)?|\.\d+(?:e[+-]?\d+)?|[()+*/%^\-])/iy;
    const tokens = [];
    while (pattern.lastIndex < text.length) {
        const match = pattern.exec(text);
        if (!match) return null;
        tokens.push(match[1]);
    }
    let i = 0;
    function take(token) {
        if (tokens[i] !== token) return false;
        i++;
        return true;
    }
    const invalid = () => { throw new SyntaxError('Check the expression'); };
    function factor() {
        if (take('+')) return factor();
        if (take('-')) return -factor();
        let value;
        if (take('(')) {
            value = sum();
            if (!take(')')) invalid();
        } else {
            value = Number(tokens[i++]);
            if (Number.isNaN(value)) invalid();
            finite(value);
        }
        if (take('%')) value /= 100;
        if (take('^')) value **= factor();
        return finite(value);
    }
    function product() {
        let value = factor();
        while (i < tokens.length) {
            if (take('*')) value *= factor();
            else if (take('/')) {
                const divisor = factor();
                if (!divisor) throw new RangeError('Cannot divide by zero');
                value /= divisor;
            } else break;
        }
        return finite(value);
    }
    function sum() {
        let value = product();
        while (i < tokens.length) {
            if (take('+')) value += product();
            else if (take('-')) value -= product();
            else break;
        }
        return finite(value);
    }
    const result = sum();
    if (i !== tokens.length) invalid();
    return {answer: number(result), kind: 'Calculation'};
}

export function calculate(query) {
    const raw = query.trim();
    const explicit = raw.startsWith('=');
    if (raw.length > 120) return explicit ? {problem: 'Use up to 120 characters'} : null;
    const text = (explicit ? raw.slice(1).trim() : raw)
        .replaceAll('×', '*').replaceAll('÷', '/').replaceAll('−', '-');
    if (!text) return explicit ? {guide: true} : null;
    try {
        const match = text.match(/^([+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*([a-z°/]+)(?:\s+(?:in|to)\s+|\s*(?:->|→)\s*)([a-z°/]+)$/i);
        if (match) {
            const result = convert(match);
            if (result) return result;
        }
        // Numbers on their own may be application names or window titles.
        if (!explicit && !/\d[\d.\s)]*[+*/^%\-]/.test(text)) return null;
        return arithmetic(text) ?? (explicit ? {problem: 'Check the expression or units'} : null);
    } catch (error) {
        if (error instanceof SyntaxError) return explicit ? {problem: error.message} : null;
        if (error instanceof RangeError) return {problem: error.message};
        throw error;
    }
}
