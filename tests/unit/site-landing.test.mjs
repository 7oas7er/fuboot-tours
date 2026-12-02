import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { test } from "node:test";

const root = join(dirname(fileURLToPath(import.meta.url)), "../..");
const indexPath = join(root, "site", "index.html");

test("site/index.html exists and links both play pages", () => {
  const html = readFileSync(indexPath, "utf8");
  assert.match(html, /FUBoot Tours/);
  assert.match(html, /href="vrml\/play-opensea\.html"/);
  assert.match(html, /href="vrml\/harbour\/play\.html"/);
});

test("play pages exist under site/vrml", () => {
  readFileSync(join(root, "site", "vrml", "play-opensea.html"), "utf8");
  readFileSync(join(root, "site", "vrml", "harbour", "play.html"), "utf8");
});

test("open-sea play page exposes a debug HUD toggle", () => {
  const html = readFileSync(join(root, "site", "vrml", "play-opensea.html"), "utf8");
  assert.match(html, /id="debug-toggle"/);
  assert.match(html, /id="debug-panel"/);
  assert.match(html, /id="debug-copy"/);
  assert.match(html, /fubootDebugWanted/);
  assert.match(html, /fubootDebugLog/);
});

test("welt.wrl wires debug ambient + Navigator set_debug", () => {
  const wrl = readFileSync(join(root, "site", "vrml", "welt.wrl"), "utf8");
  assert.match(wrl, /DEF DebugAmbient DirectionalLight/);
  assert.match(wrl, /eventIn SFBool set_debug/);
  assert.match(wrl, /window\.fubootDebug/);
  assert.match(wrl, /DEF UntergrundMaterial Material/);
  assert.match(wrl, /myUntergrundMaterial\.emissiveColor/);
  // Always-on seabed fill (stronger than harbour, weaker than debug).
  assert.match(wrl, /emissiveColor 0\.10 0\.15 0\.09/);
  assert.match(wrl, /ambientIntensity 0\.45/);
  assert.match(wrl, /new SFColor\(0\.10,\s*0\.15,\s*0\.09\)/);
  assert.match(wrl, /ambientIntensity = 0\.45/);
  // Debug still strengthens the glow.
  assert.match(wrl, /new SFColor\(0\.14,\s*0\.22,\s*0\.16\)/);
  assert.match(wrl, /ambientIntensity = 0\.55/);
  // Spot aim/coverage (idea 2): bow more floor-ward + wider; belly under/ahead.
  assert.match(wrl, /DEF Scheinwerfer SpotLight \{[^}]*direction 0 -0\.55 -1/s);
  assert.match(wrl, /DEF Scheinwerfer2 SpotLight \{[^}]*direction 0 -1 -0\.2/s);
  assert.match(wrl, /insideMesh/);
  assert.match(wrl, /fwdX/);
  assert.match(wrl, /rotAxisX/);
  assert.match(wrl, /fubootDebugLog/);
  assert.match(wrl, /field SFFloat SpawnMargin 100/);
  assert.match(wrl, /applySpawnMargin/);
});

test("open-sea debug HUD labels distinguish meshDist and aboveSafety", () => {
  const html = readFileSync(join(root, "site", "vrml", "play-opensea.html"), "utf8");
  assert.match(html, /aboveSafety/);
  assert.match(html, /meshDist/);
  assert.match(html, /SpawnMargin/);
});

test("Infocenter inner dome is switched off so spawn-above-dome keeps HUD controls", () => {
  const wrl = readFileSync(join(root, "site", "vrml", "Infocenter", "infocenter.wrl"), "utf8");
  const innerBlocks = wrl.split(/DEF InnerKuppel\b/);
  assert.equal(innerBlocks.length - 1, 4);
  for (const block of innerBlocks.slice(1)) {
    assert.match(block, /Switch\s*\{\s*whichChoice\s+-1/s);
  }
  const html = readFileSync(join(root, "site", "vrml", "play-opensea.html"), "utf8");
  assert.match(html, /welt\.wrl\?v=seabed-glow2/);
});
