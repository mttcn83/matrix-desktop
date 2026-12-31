import {describeBuild, localBuild, newerVersion, releaseLabel} from './tubes@local/updates.js';

const build = localBuild();
function expect(ok, message) {
    if (!ok) throw Error(message);
}
expect(describeBuild(build, {version:build.version, state:1}).includes('is active'), 'active');
expect(describeBuild(build, {version:build.version-1, state:1}).includes('Sign out'), 'pending');
expect(describeBuild(build, {version:build.version, state:2}).includes('inactive'), 'disabled');
expect(describeBuild(build, null).includes('Could not read'), 'no session');
expect(releaseLabel(build).includes(' · '), 'assign a codename before cutting a new minor');
expect(releaseLabel(build, 'v0.1.2') === 'v0.1.2 · Allspice', 'prototype');
expect(releaseLabel(build, 'v0.2.0') === 'v0.2.0 · Black Pepper', 'second preview series');
expect(releaseLabel(build, 'v0.2.3') === 'v0.2.3 · Black Pepper', 'preview patches');
expect(releaseLabel(build, 'rolling-v1.0.1') === 'v1.0.1 · Cardamom', 'first rolling series');
expect(releaseLabel(build, 'rolling-v1.1.12') === 'v1.1.12 · Dill Seed', 'patches keep their codename');
expect(newerVersion('v1.0.1','rolling-v1.1.0')==='v1.1.0', 'rolling Dill Seed is distinct from the archived tag');
expect(releaseLabel(build, 'v1.10.0') === 'v1.10.0', 'future minor must not borrow a name');
expect(releaseLabel(build, 'v99.0.0') === 'v99.0.0', 'unknown future major');
for (const tag of ['v1.1.0','v0.1.5','rolling-v1.0.0'])
    expect(!newerVersion('v1.0.0', tag), tag);
expect(newerVersion('v1.2.9','rolling-v1.2.10') === 'v1.2.10', 'numeric order');
expect(newerVersion('v1.2.9','v2.0.0') === 'v2.0.0', 'new major');
for (const tag of ['rolling-v1.3.0-rc1', 'https://example.invalid', 'v2.1.0suffix']) {
    let rejected = false;
    try { newerVersion('v1.0.0', tag); } catch { rejected = true; }
    expect(rejected, tag);
}
print('PASS: version comparison, active, pending and disabled builds');
