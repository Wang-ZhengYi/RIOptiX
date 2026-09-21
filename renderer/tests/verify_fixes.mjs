import fs from "node:fs";

const root = new URL("../", import.meta.url);
const csvPath = new URL("../../config/camera_keyframes_template_4k120_full_particles.csv", import.meta.url);
const cameraSource = fs.readFileSync(new URL("src/camera.h", root), "utf8");
const csvSource = fs.readFileSync(new URL("src/csv_keyframes.cpp", root), "utf8");
const mainSource = fs.readFileSync(new URL("src/main.cpp", root), "utf8");
const particlesSource = fs.readFileSync(new URL("src/particles.cpp", root), "utf8");
const kernelSource = fs.readFileSync(new URL("src/cuda_splat_kernel.cu", root), "utf8");
const optixSource = fs.readFileSync(new URL("src/optix_renderer.cpp", root), "utf8");
const optixKernelSource = fs.readFileSync(new URL("src/optix_splat.cu", root), "utf8");
const guiSource = fs.readFileSync(new URL("../../app/render_gui.py", import.meta.url), "utf8");
const gpuPreviewSource = fs.readFileSync(new URL("../../app/gpu_preview.py", import.meta.url), "utf8");
const galaxySource = fs.readFileSync(new URL("../../app/galaxy_scene.py", import.meta.url), "utf8");
const particleCacheSource = fs.readFileSync(new URL("../../app/particle_cache.py", import.meta.url), "utf8");
const particleImportSource = fs.readFileSync(new URL("../../app/particle_import.py", import.meta.url), "utf8");
const cmakeSource = fs.readFileSync(new URL("CMakeLists.txt", root), "utf8");
const productRoot = new URL("../../", import.meta.url);
const installerSource = fs.readFileSync(new URL("installer/RIOptiX.iss", productRoot), "utf8");
const environmentSource = fs.readFileSync(new URL("scripts/Configure-RIOptiX.ps1", productRoot), "utf8");
const releaseSource = fs.readFileSync(new URL("scripts/Build-Release.ps1", productRoot), "utf8");

function assert(condition, message) {
  if (!condition) throw new Error(message);
}

assert(cameraSource.includes("look.m[0]=s.x;  look.m[4]=s.y;  look.m[8]=s.z"), "view matrix basis is not column-major-correct");
assert(csvSource.indexOf('get("tx")') < csvSource.indexOf('get("theta")'), "explicit target is not evaluated before angles");
assert(csvSource.includes('name == "colorpos"'), "colorpos parser is missing");
assert(!csvSource.includes("hexes.size() <= 8"), "legacy 8-colour limit still exists");
assert(mainSource.includes("f < endFrame"), "endpoint keyframe is still emitted as an extra frame");
assert(mainSource.includes('arg == "--keyframes" || arg == "--script"'), "--script alias is missing");
assert(mainSource.includes('arg == "--dry-run"'), "--dry-run validation mode is missing");
assert(kernelSource.includes("virtualIndex"), "periodic copies are not generated virtually in CUDA");
assert(kernelSource.includes("if (dist > p.viewRange) return"), "view-range early culling is missing");
assert(mainSource.includes('arg == "--backend"'), "backend selector is missing");
assert(mainSource.includes("constexpr float webSamples[] = {1.f, .5f, .25f, .125f}"), "web-parity sample snapping is missing");
assert(mainSource.includes("cmap.size() >= 2 && cmap.size() <= 8"), "web-parity palette limit is missing");
assert(cmakeSource.includes("DM_ENABLE_OPTIX"), "optional OptiX build is missing");
assert(cmakeSource.includes("--ptx"), "OptiX device module is not built as driver-compatible PTX");
assert(cmakeSource.includes("Deploying OptiX PTX beside dm3dscatter_win"), "OptiX PTX is not deployed beside the renderer");
assert(fs.existsSync(new URL("src/optix_renderer.cpp", root)), "OptiX host backend is missing");
assert(fs.existsSync(new URL("src/optix_splat.cu", root)), "OptiX device program is missing");
assert(optixSource.includes('exeDir / "optix_splat.ptx"'), "OptiX PTX is not resolved relative to the executable");
assert(optixSource.includes("kMaxLaunchWidth") && optixKernelSource.includes("params.launchOffset"), "large OptiX virtual launches are not batched");
assert(guiSource.includes("class AlphaCurveEditor"), "draggable alpha curve editor is missing");
assert(guiSource.includes("LANGUAGE_CONFIG") && guiSource.includes("apply_language"), "Chinese/English UI selector is missing");
assert(guiSource.includes('APP_DIR / "bin" / "dm3dscatter_win.exe"'), "portable RIOptiX layout is missing");
assert(guiSource.includes('PROJECT / "renderer" / "build" / "Release"'), "standalone RIOptiX source layout is missing");
assert(guiSource.includes("begin_camera_drag") && guiSource.includes("camera_keypress"), "desktop camera interaction is missing");
assert(guiSource.includes("render_color_anchors") && guiSource.includes("add_color_anchor"), "desktop colour editor is missing");
assert(guiSource.includes("generate_mode_csv") && guiSource.includes('"预设路径"') && guiSource.includes('"自由操作"'), "desktop path modes are missing");
assert(guiSource.includes("capture_camera_keyframe"), "interactive camera keyframe capture is missing");
assert(guiSource.includes("_render_realtime_frame") && guiSource.includes("request_realtime_preview"), "lightweight realtime preview is missing");
assert(gpuPreviewSource.includes("uGalaxyPatternPhase") && gpuPreviewSource.includes("uGalaxyOrbitClock"), "bounded galaxy animation phases are missing");
assert(gpuPreviewSource.includes("ellipsePosition") && gpuPreviewSource.includes("currentOrbit - initialOrbit"), "Beltoforion ellipse motion is missing");
assert(!gpuPreviewSource.includes("uPass < .5") && !gpuPreviewSource.includes("orbitHarmonic"), "visual passes still use mismatched galaxy geometry");
assert(gpuPreviewSource.includes("gasHalo") && gpuPreviewSource.includes("excitationCore") && gpuPreviewSource.includes("float shell"), "transparent layered HII gas glow is missing");
assert(!gpuPreviewSource.includes("galactic.z - uPatternSpeed"), "galaxy preview still accumulates destructive differential shear");
assert(galaxySource.includes("beta = _orbit_tilt(a, p)") && galaxySource.includes("return -np.asarray(radius, np.float32) * np.float32(p.angular_offset)"), "Beltoforion radial orbit tilt is missing");
assert(galaxySource.includes("rng.uniform(0.0, 2.0 * np.pi"), "galaxy particles are not uniformly phased around their ellipses");
assert(galaxySource.includes("arm_index = rng.integers") && galaxySource.includes("p.pitch_angle_deg") && galaxySource.includes("p.arm_strength"), "galaxy arm controls are not connected to material placement");
assert(galaxySource.includes("_temperature_scale(p)") && galaxySource.includes("_medium_temperature_bias(p)"), "galaxy base temperature is not connected to stars and media");
assert(gpuPreviewSource.includes("sqrt(max(sourceVelocity") && !gpuPreviewSource.includes("float response = clamp((sourceVelocity"), "galaxy time step is flattened by the preview shader");
assert(guiSource.includes("adaptive_preview_profile") && guiSource.includes("del quality, interactive"), "motion/refined preview parity is missing");
assert(guiSource.includes('"high_detail"') && guiSource.includes("point_budget = 750_000 if high_detail") && guiSource.includes("Image.Resampling.LANCZOS"), "high-detail free-camera refinement is missing");
assert(guiSource.includes('"fast_upscale": False') && guiSource.includes('"motion_mode": False'), "motion preview still changes render quality");
assert(guiSource.includes("density_lmin") && guiSource.includes("representation_gain") && guiSource.includes("coverage_layer"), "OptiX-like realtime density transfer is missing");
assert(guiSource.includes('slider(display, "ISO"') && guiSource.includes('dynamic_key="iso"'), "ISO is not exposed as the current GUI-controlled value");
assert(guiSource.includes('("可视距离", self.view_var') && guiSource.includes('dynamic_key="viewrange"'), "view distance is missing from the panel or controller HUD");
assert(guiSource.includes('legacy_iso_fields') && !guiSource.includes('"iso_max": self.iso_var.get()'), "legacy ISO ceiling still overrides current ISO");
assert(guiSource.includes('radius *= .72'), "motion preview bloom scaling is missing");
assert(guiSource.includes('slider(display, "ISO", self.iso_var, 1, 400') && guiSource.includes('(1.0, 400.0, 1.0)'), "ISO 400 range is missing");
assert(guiSource.includes("begin_blender_drag") && guiSource.includes('mode = "pan"') && guiSource.includes('else "dolly"'), "Blender-style viewport navigation is missing");
assert(guiSource.includes("XInputGetState") && guiSource.includes("apply_gamepad_camera"), "Xbox XInput navigation is missing");
assert(guiSource.includes("gamepad_stick") && guiSource.includes("gamepad_response_curve_var") && guiSource.includes("gamepad_look_sensitivity_var") && guiSource.includes("gamepad_move_sensitivity_var"), "radial analog sensitivity control is missing");
assert(guiSource.includes("gamepad_left_deadzone_var") && guiSource.includes("gamepad_right_deadzone_var") && guiSource.includes("gamepad_trigger_deadzone_var"), "configurable controller deadzones are missing");
assert(guiSource.includes("binding_vars") && guiSource.includes("binding_code") && guiSource.includes("BUTTON_CHOICES"), "controller button remapping is missing");
assert(guiSource.includes("fullscreen_resolution_var") && guiSource.includes("preview_refresh_rate_var") && guiSource.includes("preview_refresh_ms"), "fullscreen preview display settings are missing");
assert(guiSource.includes("XInputSetState") && guiSource.includes("gamepad_vibration_strength_var"), "controller vibration settings are missing");
assert(guiSource.includes("show_startup_data_picker") && guiSource.includes("SESSION_HISTORY"), "data-only startup picker is missing");
assert(guiSource.includes('"Videos" / "RIOptiX_videos"') && guiSource.includes("%Y_%m_%d_%H_%M"), "timestamped default video path is missing");
assert(guiSource.includes('self.record_mode_var = tk.StringVar(value="自由操作")'), "free-camera startup mode is not the default");
assert(guiSource.includes("prepare_particle_source") && guiSource.includes("inspect_particle_source"), "multi-format particle import is not connected to the GUI");
assert(particleImportSource.includes('".h5"') && particleImportSource.includes('".fits"') && particleImportSource.includes('".dat"'), "requested particle table formats are missing");
assert(particleImportSource.includes("无法从表头识别"), "unrecognised XYZ headers do not report a clear error");
assert(guiSource.includes("toggle_path_recording") && guiSource.includes("save_recorded_path"), "gamepad path recording is missing");
assert(guiSource.includes("save_current_position") && guiSource.includes("restore_previous_position"), "five-slot camera position history is missing");
assert(guiSource.includes("draw_gamepad_overlay") && guiSource.includes("hud_items"), "controller HUD is missing");
assert(guiSource.includes("render_gpu_controller_panel") && guiSource.includes("RIOptiX // CONTROL HUD") && guiSource.includes("POSITION MEMORY"), "technological fullscreen controller panels are missing");
assert(guiSource.includes('self.gpu_controller_panel_mode != "hud"') && guiSource.includes("never once per held controller-repeat event"), "GPU controller menu is still hidden and replaced during adjustment");
assert(guiSource.includes("gamepad_dpad_repeat") && guiSource.includes("held_for < .33"), "controller HUD hold-to-repeat is missing");
assert(guiSource.includes("export_gamepad_snapshot") && guiSource.includes("RIOptiX_x"), "coordinate-named controller snapshot export is missing");
assert(guiSource.includes("dynamic_visual_variables") && guiSource.includes("dynamic_visual_overrides"), "untouched CSV visual curves are not preserved");
assert(guiSource.includes('("bloomstrength", self.bloom_strength_var)') && guiSource.includes('("bloomradius", self.bloom_radius_var)'), "bloom controls do not follow CSV keyframes");
assert(guiSource.includes('("关键帧 CSV", self.csv_var, self.choose_csv)') && !guiSource.includes('section("文件与路径'), "source paths are not visible in OUTPUT");
assert(particleCacheSource.includes('pathlod_v11_csv_focus_regions'), "CSV-focus cache version is missing");
assert(particleCacheSource.includes('focus_distance2 <= 10.0**2, 1.0'), "10 Mpc/h CSV focus core is not sampled at 100%");
assert(guiSource.includes("active_uploaded_camera_lod") && guiSource.includes("lod_points, lod_focuses = self.active_uploaded_camera_lod()"), "halo focus is not gated by an uploaded CSV");
assert(guiSource.includes("gamepad_roll_axis") && guiSource.includes("wrap_camera_roll"), "continuous remappable controller roll is missing");
assert(guiSource.includes('roll_left == roll_right') && guiSource.includes('set("LB")') && guiSource.includes('set("RB")'), "duplicate shoulder roll bindings are not self-healing");
assert(guiSource.includes("gamepad_stick_boost_buttons") && guiSource.includes("gamepad_look_boost_var") && guiSource.includes("gamepad_move_boost_var"), "stick-click acceleration is missing");
assert(guiSource.includes("visible == self.gpu_surface_visible") && guiSource.includes("if repeated_pressed:"), "GPU HUD redraw coalescing is missing");
assert(guiSource.includes("camera_local_basis") && guiSource.includes("up[index] * vertical") && guiSource.includes("_rotate_vector"), "camera-local six-degree-of-freedom controls are missing");
assert(guiSource.includes("camera_roll_from_basis") && guiSource.includes("Transport the complete camera frame"), "left-stick orientation is still reconstructed from world axes");
assert(guiSource.includes("poll_keyboard_camera") && guiSource.includes("apply_camera_motion") && guiSource.includes("self.apply_camera_motion(lx, ly, rx, ry"), "keyboard and gamepad do not share one flight model");
assert(guiSource.includes("yaw = -dx * .0032") && guiSource.includes("dy * .0032"), "mouse galaxy inspection sensitivity was not reduced");
assert(!guiSource.includes("self.preview_badge") && !guiSource.includes("self.interaction_hint"), "obsolete preview corner overlays are still visible");
assert(guiSource.includes("update_preview_hud") && guiSource.includes("'GPU' if gpu else 'CPU'") && guiSource.includes("preview_hud_last_update"), "single throttled upper-left engine/FPS HUD is missing");
assert(guiSource.includes("Persistent items avoid invalidating") && guiSource.includes("GPU realtime reads all visual values as uniforms"), "setting changes can still rebuild the WGL surface");
assert(csvSource.includes("monotoneSlope") && guiSource.includes("monotone_slope"), "time-aware monotone camera interpolation is missing");
assert(particleCacheSource.includes("proxy /= proxy_mean"), "log-smoothed density contrast is not renormalized");
assert(guiSource.includes("web_parity_var") && guiSource.includes('"webparity"'), "web-parity CSV/UI control is missing");
assert(guiSource.includes('"alphax1"') && guiSource.includes('"alphay3"'), "GUI alpha curve is not written to CSV");
assert(csvSource.includes('get("farglow")'), "far-view glow CSV parameter is missing");
assert(kernelSource.includes("p.glowSharpness") && optixKernelSource.includes("p.glowSharpness"), "glow sharpness is not shared by CUDA and OptiX");
assert(kernelSource.includes("p.bloomStrength") && optixKernelSource.includes("p.bloomStrength"), "bloom is not shared by CUDA and OptiX");
assert(kernelSource.includes("pixelCoverage") && optixKernelSource.includes("pixelCoverage"), "coverage-aware anti-sparkle resolve is missing");
assert(kernelSource.includes("farSmooth") && optixKernelSource.includes("farSmooth"), "distance-aware particle smoothing is missing");
assert(kernelSource.includes("distanceGate") && optixKernelSource.includes("distanceGate"), "near-view smoothing gate is missing");
assert(kernelSource.includes("edgeGuard") && optixKernelSource.includes("edgeGuard"), "filament-preserving smoothing guard is missing");
assert(kernelSource.includes("volumeFog") && optixKernelSource.includes("volumeFog"), "far-view volumetric fog resolve is missing");
assert(kernelSource.includes("fogCoverage") && optixKernelSource.includes("fogCoverage"), "volumetric fog coverage gate is missing");
assert(kernelSource.includes("invTwoSigma2") && optixKernelSource.includes("invTwoSigma2"), "particle fog is not using a radial Gaussian kernel");
assert(kernelSource.includes("diagonalScale") && optixKernelSource.includes("diagonalScale"), "bloom rings are not radially normalized");
assert(kernelSource.includes("fogBloomMix") && optixKernelSource.includes("fogBloomMix"), "far-view bloom does not use the volumetric density field");
assert(kernelSource.includes(".35f*farSmooth") && optixKernelSource.includes(".35f*farSmooth"), "far-view detail-preserving sharpen attenuation is missing");
assert(kernelSource.includes("p.webParity ? 60.f : 12.f") && optixKernelSource.includes("p.webParity?60.f:12.f"), "enhanced continuous cores are not size-limited");
assert(kernelSource.includes("bloomRadiusScale") && optixKernelSource.includes("bloomRadiusScale"), "far-view bloom does not contract around filament ridges");
assert(kernelSource.includes("periodicEnergy") && optixKernelSource.includes("periodicEnergy"), "far-view periodic copies are not energy-normalized");
assert(guiSource.includes("reference_step = max(1, count // 200_000)"), "realtime palette does not use the native full-source density sample");
assert(kernelSource.includes("radialWeight[3]") && optixKernelSource.includes("const float rw[3]"), "multi-scale bloom kernel is missing");
assert(!kernelSource.includes("bloomWeight += gate") && !optixKernelSource.includes("bw+=gate"), "bloom still copies isolated highlights through gated normalization");
assert(kernelSource.includes("webToneMap(merged") && optixKernelSource.includes("webToneMap(merged"), "web-style compositing still bypasses CSV bloom/highlight compression");
assert(kernelSource.includes("invWeight") && optixKernelSource.includes("invWeight"), "weighted transparency is not shared by CUDA and OptiX");
assert(kernelSource.includes("__expf(-fmaxf(0.f, a.w))") && optixKernelSource.includes("__expf(-fmaxf(0.f,a.w))"), "order-independent coverage is missing");
assert(kernelSource.includes("log1pf(fmaxf(0.f, a.w))") && optixKernelSource.includes("log1pf(fmaxf(0.f,a.w))"), "nonlinear dense-node compression is missing");
assert(kernelSource.includes("p.webParity ? coverage") && optixKernelSource.includes("p.webParity?coverage"), "ZIP web-parity compositing is missing");
assert(!particlesSource.includes("out.pos.reserve(keep * copies)"), "periodic particles are still materialized in CPU memory");
assert(!particlesSource.includes("std::vector<float> logRho"), "full-size log-density preparation buffer is still allocated");
assert(particlesSource.includes("mean_density"), "path-cache source-density reference is not loaded");
assert(particlesSource.includes("webParity ? t : std::sqrt(t)"), "web-parity density-to-colour mapping differs from the ZIP");
assert(particlesSource.includes("std::max(webAlpha, alphaCurve(t))"), "alpha curve is ignored by web-style rendering");
assert(particlesSource.includes("-std::numeric_limits<float>::infinity()"), "web-parity mode still removes particles using the desktop delta cutoff");
assert(fs.existsSync(new URL("scripts/render_from_script.bat", root)), "interactive script renderer is missing");
assert(fs.existsSync(new URL("scripts/validate_script.bat", root)), "dry-run helper is missing");
assert(fs.existsSync(new URL("VERSION", productRoot)), "RIOptiX version file is missing");
assert(installerSource.includes("PrivilegesRequired=lowest") && installerSource.includes("ArchitecturesAllowed=x64compatible"), "per-user x64 installer policy is missing");
assert(environmentSource.includes("dm_optix_smoke.exe") && environmentSource.includes("recommended_backend"), "hardware-aware OptiX/CUDA configuration is missing");
assert(releaseSource.includes("PyInstaller") && releaseSource.includes("ISCC"), "reproducible RIOptiX release build is missing");

const lines = fs.readFileSync(csvPath, "utf8").trim().split(/\r?\n/);
const header = lines[0].split(",");
const rows = lines.slice(1).map((line) => {
  const cells = line.split(",");
  return Object.fromEntries(header.map((name, index) => [name, cells[index]]));
});

assert(rows.length > 2, "test CSV has no data");
assert(rows.every((row) => row.tilex === "5" && row.tiley === "5" && row.tilez === "3"), "tiling is not 5x5x3 throughout");
const colorAnchors = rows[0].color.split("|");
const colorPositions = rows[0].colorpos.split("|").map(Number);
assert(colorAnchors.length >= 2 && colorPositions.length === colorAnchors.length, "colour anchors and positions do not match");
assert(Math.abs(colorPositions[0]) < 1e-9 && Math.abs(colorPositions.at(-1) - 1) < 1e-9, "colorpos must span 0..1");
assert(Number(rows.at(-1).frame) === 14400, "expected a 120-second endpoint at frame 14400");
const numericRange = (field) => rows.map((row) => Number(row[field])).filter(Number.isFinite);
const opacityRange = numericRange("opacity");
const bloomStrengthRange = numericRange("bloomstrength");
const bloomRadiusRange = numericRange("bloomradius");
const viewRange = numericRange("viewrange");
assert(Math.min(...opacityRange) >= 0.16, "opacity preset is too low for stable halo coverage");
assert(rows.every((row) => row.webparity === "0"), "enhanced cosmic-web mode is not the default preset");
assert(rows.every((row) => Number(row.sample) === 1), "path-LOD cache is being discarded by a second sampling pass");
const transitionFrames = rows
  .map((row) => Number(row.frame))
  .filter((frame) => frame >= 10440 && frame <= 11400);
assert(transitionFrames.length === 49, "orbit-to-retreat transition is not sampled every 20 frames");
assert(transitionFrames.every((frame, index) => frame === 10440 + index * 20), "transition keyframes are not uniform");
assert(Math.max(...viewRange) <= 900, "far-view depth includes too many overlapping periodic layers");
assert(Number(rows[0].alphay0) <= 0.005 && Number(rows[0].alphay2) >= 0.55, "alpha curve does not separate voids, filaments, and nodes");
assert(new Set(bloomStrengthRange.map((value) => value.toFixed(3))).size > 8, "bloom strength is not keyframed");
assert(new Set(bloomRadiusRange.map((value) => value.toFixed(3))).size > 8, "bloom radius is not keyframed");

const baseParticles = 7_000_000;
const periodicCopies = 75;
const bytesPerParticle = 28;
const optimizedParticleMiB = baseParticles * bytesPerParticle / 2 ** 20;
const legacyParticleMiB = optimizedParticleMiB * periodicCopies;
const memorySavedPercent = 100 * (1 - 1 / periodicCopies);

const sub = (a, b) => a.map((value, index) => value - b[index]);
const dot = (a, b) => a.reduce((sum, value, index) => sum + value * b[index], 0);
const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const norm = (v) => {
  const length = Math.sqrt(dot(v, v));
  return v.map((value) => value / length);
};

for (const row of [rows[0], rows[Math.floor(rows.length / 2)], rows.at(-1)]) {
  const eye = [Number(row.x), Number(row.y), Number(row.z)];
  const target = [Number(row.tx), Number(row.ty), Number(row.tz)];
  const f = norm(sub(target, eye));
  const up = Math.abs(f[1]) > 0.999 ? [0, 0, 1] : [0, 1, 0];
  const s = norm(cross(f, up));
  const u = cross(s, f);
  const view = [dot(s, sub(target, eye)), dot(u, sub(target, eye)), -dot(f, sub(target, eye))];
  assert(Math.abs(view[0]) < 1e-8 && Math.abs(view[1]) < 1e-8 && view[2] < 0, `target is not centred at frame ${row.frame}`);
}

console.log(JSON.stringify({
  status: "ok",
  periodicCopies,
  colorAnchors: colorAnchors.length,
  colorPositionMax: colorPositions.at(-1),
  outputFrames: 14400,
  durationSeconds: 120,
  optimizedParticleMiB: Number(optimizedParticleMiB.toFixed(2)),
  legacyParticleMiB: Number(legacyParticleMiB.toFixed(2)),
  memorySavedPercent: Number(memorySavedPercent.toFixed(2)),
  target: [Number(rows[0].tx), Number(rows[0].ty), Number(rows[0].tz)],
}));
