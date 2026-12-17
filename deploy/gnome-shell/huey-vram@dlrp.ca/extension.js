import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import St from 'gi://St';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as PanelMenu from 'resource:///org/gnome/shell/ui/panelMenu.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';

// Workstation alert bands, not firmware limits.
function thermalState(c) {
    if (!Number.isFinite(c) || c < 0 || c > 120)
        return {detail: 'GPU core temperature unavailable', badge: '', color: '#d0d0d0'};
    const base = 'GPU core · ' + c + '°C';
    if (c >= 80)
        return {detail: base + ' · Hot', badge: c + '°C', color: '#ff827c'};
    if (c >= 75)
        return {detail: base + ' · Warm', badge: c + '°C', color: '#ffd075'};
    return {detail: base, badge: '', color: '#d0d0d0'};
}

// HBM monitoring: one NVIDIA card on this i9.
function readHbm(output) {
    if (!/^\s*Attached GPUs\s*:\s*1\s*$/m.test(output))
        return {};
    const temp = /^\s*Memory Current Temp\s*:\s*(-?\d+)\s*C\s*$/m.exec(output);
    const max = /^\s*Memory Max Operating Temp\s*:\s*(\d+)\s*C\s*$/m.exec(output);
    return {temp: temp ? Number(temp[1]) : undefined, max: max ? Number(max[1]) : undefined};
}

function hbmState(temp, max) {
    if (!Number.isFinite(temp) || temp < 0 || temp > 120)
        return {detail: 'HBM temperature unavailable', badge: '', rank: 0, color: '#d0d0d0'};
    const limit = Number.isFinite(max) && max >= 60 && max <= 110 ? max : 85;
    const rank = temp >= 80 ? 2 : temp >= 75 ? 1 : 0;
    const detail = 'HBM · ' + temp + '°C' + ['', ' · Warm', ' · Hot'][rank] +
        (limit === max ? ' · max ' + max + '°C' : '');
    return {detail, badge: rank ? 'HBM ' + temp + '°C' : '', rank,
        color: ['#d0d0d0', '#ffd075', '#ff827c'][rank]};
}

// Compact Huey layout.
function modelView(m) {
    const known = m.data.state === 'on' || m.data.state === 'off';
    const action = !known && !m.busy && m.data.action ?
        (m.data.action === 'start' ? 'Start Ollama' : 'Retry') : '';
    const info = m.data.state === 'on' && !m.busy ?
        (/([0-9.]+ GiB) VRAM/.exec(m.data.label)?.[1] ?? '') : '';
    const detail = m.busy ? '' : m.notice ||
        (!known && action !== 'Start Ollama' && m.data.label !== 'Checking…' ? m.data.label : '');
    return {known, action, info, detail};
}

// A loaded runner can be idle or busy; /api/ps does not tell us which.
function workloadView(data) {
    const loaded = data?.loaded;
    const installed = data?.installed;
    const isList = x => x && typeof x === 'object' && !Array.isArray(x);
    const ready = isList(loaded);
    const local = isList(installed);
    const entries = new Set([
        ...Object.keys(ready ? loaded : {}),
        ...Object.keys(local ? installed : {}),
    ]);
    const tags = [...entries].sort((a, b) =>
        Number(ready && Object.hasOwn(loaded, b)) -
        Number(ready && Object.hasOwn(loaded, a)) || a.localeCompare(b));
    const rows = tags.slice(0, 15).map(tag => {
        const active = ready && Object.hasOwn(loaded, tag);
        const vram = active ? loaded[tag] : null;
        let state = !ready ? 'Load state unknown' : 'Not loaded';
        if (active)
            state = vram === 0 ? 'Loaded · 0 GiB VRAM' :
                Number.isFinite(vram) && vram > 0 ?
                    'Loaded · ' + (vram / (2 ** 30)).toFixed(1) + ' GiB VRAM' :
                    'Loaded · VRAM unknown';
        const name = tag.length > 36 ? tag.slice(0, 35) + '…' : tag;
        return name + '  |  ' + state;
    });
    if (tags.length > rows.length)
        rows.push('+' + (tags.length - rows.length) + ' more models');
    if (!rows.length)
        rows.push(ready && local ? 'No models found' : 'Model list unavailable');
    const comfy = data?.comfy;
    const queueKnown = Number.isSafeInteger(comfy?.running) && comfy.running >= 0 &&
        Number.isSafeInteger(comfy?.queued) && comfy.queued >= 0;
    return {
        summary: ready ? Object.keys(loaded).length + ' loaded' : 'Unavailable',
        rows,
        comfy: !queueKnown ? 'Unavailable' :
            comfy.running || comfy.queued ? comfy.running + ' running / ' + comfy.queued + ' queued' :
            'Queue empty',
    };
}

const GAMING_RELEASE = String.raw`"""Ask a verified Ollama version to release only known Huey models when idle."""
import json
import urllib.request

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):
        return None

def call(path, data=None):
    body = None if data is None else json.dumps(data).encode()
    req = urllib.request.Request('http://127.0.0.1:11434' + path, data=body,
                                 headers={'Content-Type': 'application/json'})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    with opener.open(req, timeout=1.1) as response:
        content = response.read(1_048_577)
    if len(content) > 1_048_576:
        raise ValueError('oversize response')
    return json.loads(content)

def loaded():
    items = call('/api/ps')['models']
    if not isinstance(items, list):
        raise ValueError('bad model list')
    return {x.get('model') or x.get('name') for x in items if isinstance(x, dict)}

def release():
    # This release defers expiry until all active references are complete.
    targets = ('qwen3.6:35b', 'embeddinggemma:latest')
    errors = (OSError, ValueError, TypeError, KeyError, AttributeError)
    try:
        if call('/api/version').get('version') != '0.40.21':
            return 'Ollama unchanged · unverified version'
        present = loaded()
    except errors:
        return 'Ollama unchanged · status unavailable'
    targets = [tag for tag in targets if tag in present]
    if not targets:
        return 'No Huey Ollama models loaded'
    accepted = []
    for tag in targets:
        try:
            reply = call('/api/generate', {'model': tag, 'prompt': '', 'keep_alive': 0, 'stream': False})
            if reply.get('done_reason') == 'unload':
                accepted.append(tag)
        except errors:
            continue
    if len(accepted) != len(targets):
        return 'Ollama release not fully confirmed'
    try:
        if any(tag in loaded() for tag in accepted):
            return 'Ollama release requested · waiting for idle'
    except errors:
        return 'Ollama release requested · status unavailable'
    return 'Huey Ollama models released'

if __name__ == '__main__':
    print(json.dumps(release()))
`;

export default class HueyVram extends Extension {
    enable() {
        const session = this._session = {};
        this._indicator = new PanelMenu.Button(0, 'V100 VRAM', false);
        this._label = new St.Label({
            text: 'VRAM', y_align: Clutter.ActorAlign.CENTER,
            style: 'color: #86f986; font-family: monospace;',
        });
        const panelLabels = new St.BoxLayout({style: 'spacing: 7px;'});
        panelLabels.add_child(this._label);
        const track = new St.BoxLayout({y_align: Clutter.ActorAlign.CENTER, style: 'spacing: 2px;'});
        this._barCells = Array.from({length: 8}, () => {
            const cell = new St.Widget({style: 'width: 6px; height: 8px; border-radius: 2px; background-color: #325036;'});
            track.add_child(cell);
            return cell;
        });
        panelLabels.add_child(track);
        this._barPercent = new St.Label({
            text: '—', y_align: Clutter.ActorAlign.CENTER,
            style: 'color: #86f986; font-family: monospace; min-width: 30px;',
        });
        panelLabels.add_child(this._barPercent);
        this._heatBadge = new St.Label({
            text: '', visible: false, y_align: Clutter.ActorAlign.CENTER,
        });
        panelLabels.add_child(this._heatBadge);
        this._indicator.add_child(panelLabels);
        Main.panel.addToStatusArea(this.uuid, this._indicator, 0, 'right');

        const menu = this._indicator.menu;
        this._buildPurge(menu);
        const header = new PopupMenu.PopupBaseMenuItem({reactive: false, can_focus: false});
        const column = new St.BoxLayout({
            orientation: Clutter.Orientation.VERTICAL, x_expand: true, style: 'spacing: 6px;',
        });
        const summary = new St.BoxLayout({x_expand: true, style: 'spacing: 16px;'});
        summary.add_child(new St.Label({text: 'Tesla V100', style: 'font-weight: bold;'}));
        this._capacity = new St.Label({text: 'Checking…', x_expand: true,
            x_align: Clutter.ActorAlign.END});
        summary.add_child(this._capacity);
        column.add_child(summary);
        const temps = new St.BoxLayout({x_expand: true, style: 'spacing: 16px;'});
        this._temperature = new St.Label({text: 'Core —'});
        this._memoryTemperature = new St.Label({text: 'HBM —', x_expand: true,
            x_align: Clutter.ActorAlign.END});
        temps.add_child(this._temperature);
        temps.add_child(this._memoryTemperature);
        column.add_child(temps);
        const gauge = new St.BoxLayout({style: 'spacing: 3px;', x_expand: true});
        this._detailCells = Array.from({length: 16}, () => {
            const cell = new St.Widget({x_expand: true,
                style: 'height: 4px; border-radius: 2px; background-color: rgba(134,249,134,0.19);'});
            gauge.add_child(cell);
            return cell;
        });
        column.insert_child_at_index(gauge, 1);
        header.add_child(column);
        menu.addMenuItem(header);
        this._addSection(menu, 'MODEL CONTROLS');
        this._rows = {
            qwen: this._addModel(menu, 'qwen', 'Qwen 35B'),
            whisper: this._addModel(menu, 'whisper', 'Whisper large-v3'),
            kokoro: this._addModel(menu, 'kokoro', 'Kokoro Voice'),
        };
        this._embeddingRow = new PopupMenu.PopupMenuItem('EmbeddingGemma',
            {reactive: false, can_focus: false});
        menu.addMenuItem(this._embeddingRow);
        this._addSection(menu, 'WORKLOAD STATUS');
        this._modelInventory = new PopupMenu.PopupSubMenuMenuItem('Ollama models');
        this._inventoryStatus = this._statusLabel();
        const labelIndex = this._modelInventory.get_children().indexOf(this._modelInventory.label);
        this._modelInventory.label.x_expand = true;
        this._modelInventory.insert_child_at_index(this._inventoryStatus, labelIndex + 1);
        menu.addMenuItem(this._modelInventory);
        const comfy = new PopupMenu.PopupMenuItem('ComfyUI', {reactive: false, can_focus: false});
        comfy.label.x_expand = true;
        this._comfyStatus = this._statusLabel();
        comfy.add_child(this._comfyStatus);
        menu.addMenuItem(comfy);
        this._workloadKey = null;
        this._showWorkloads(null);
        this._syncGamingMode();
        this._renderModels();
        menu.connect('open-state-changed', (_menu, open) => {
            if (!open && this._purgeArmed) {
                this._purgeArmed = false;
                this._purgeButton.label = 'Clear VRAM';
                this._purgeNote.hide();
            }
            if (open) {
                this._refreshMemory();
                this._refreshModels();
            }
        });
        this._lastPoll = 0;
        this._lastHbm = 0;
        this._refreshHbm();
        this._refreshMemory();
        this._timer = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, 2, () => {
            if (this._session !== session)
                return GLib.SOURCE_REMOVE;
            this._syncGamingMode();
            this._refreshMemory();
            this._refreshHbm();
            const now = GLib.get_monotonic_time();
            const verifying = this._clearFollowUntil > now;
            if ((menu.isOpen || verifying) &&
                now - this._lastPoll >= (verifying ? 1_500_000 : 6_000_000))
                this._refreshModels();
            if (this._clearFollowUntil && !verifying)
                this._updateClearReport();
            return GLib.SOURCE_CONTINUE;
        });
    }

    _statusLabel() {
        return new St.Label({text: '', x_align: Clutter.ActorAlign.END,
            y_align: Clutter.ActorAlign.CENTER, style: 'font-size: 0.85em;'});
    }

    _addSection(menu, text) {
        menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());
        const row = new PopupMenu.PopupMenuItem(text, {reactive: false, can_focus: false});
        row.label.set_style('font-size: 0.75em; font-weight: bold;');
        row.set_style('padding-top: 2px; padding-bottom: 2px;');
        menu.addMenuItem(row);
    }

    _buildPurge(menu) {
        this._purgeArmed = false;
        this._purgeWorking = false;
        this._readEpoch = 0;
        this._clearFollowUntil = 0;
        this._modeFile = Gio.File.new_for_path(
            GLib.build_filenamev([GLib.get_user_runtime_dir(), 'huey-gaming-mode']));
        this._gamingMode = false;
        const row = new PopupMenu.PopupBaseMenuItem({reactive: false, can_focus: false});
        const group = new St.BoxLayout({orientation: Clutter.Orientation.VERTICAL,
            x_expand: true, style: 'spacing: 6px;'});
        this._purgeButton = new St.Button({label: 'Clear VRAM', style_class: 'button',
            x_expand: true, x_align: Clutter.ActorAlign.START, reactive: true,
            can_focus: true, style: 'font-size: 0.88em; padding: 3px 10px;'});
        this._purgeNote = new St.Label({text: '', visible: false,
            style: 'font-size: 0.85em;'});
        const actions = new St.BoxLayout({x_expand: true, style: 'spacing: 6px;'});
        this._gamingButton = new St.Button({label: 'Gaming Mode', style_class: 'button',
            x_expand: true, reactive: true, can_focus: true,
            style: 'font-size: 0.88em; padding: 3px 10px;'});
        this._purgeButton.x_align = Clutter.ActorAlign.FILL;
        this._gamingNote = new St.Label({text: 'New model loads paused in this panel.',
            visible: false, style: 'font-size: 0.85em;'});
        this._gamingFree = new St.Label({text: '', visible: false,
            style: 'font-size: 0.85em;'});
        actions.add_child(this._purgeButton);
        actions.add_child(this._gamingButton);
        group.add_child(actions);
        group.add_child(this._gamingNote);
        group.add_child(this._gamingFree);
        group.add_child(this._purgeNote);
        this._gamingButton.connect('clicked', () => {
            if (this._mutation || this._gamingJob)
                return;
            try {
                if (this._modeFile.query_exists(null))
                    this._modeFile.delete(null);
                else
                    GLib.file_set_contents(this._modeFile.get_path(), 'on\n');
            } catch (error) {
                Main.notify('Huey VRAM', 'Could not change Gaming Mode.');
                logError(error, 'Huey Gaming Mode');
                return;
            }
            this._syncGamingMode();
            if (this._gamingMode) {
                this._gamingNote.text = 'Checking what Ollama can release…';
                this._refreshMemory();
                this._releaseGamingOllama();
            }
            if (this._purgeArmed) {
                this._purgeArmed = false;
                this._purgeButton.label = 'Clear VRAM';
                this._purgeNote.hide();
            }
            this._renderModels();
        });
        row.add_child(group);
        menu.addMenuItem(row);
        this._purgeButton.connect('clicked', () => {
            if (this._mutation || this._purgeWorking)
                return;
            if (!this._purgeArmed) {
                this._purgeArmed = true;
                this._purgeButton.label = 'Confirm unload';
                this._purgeNote.text = 'Finish chats, indexing and transcription first.\nClose this menu to cancel.';
                this._purgeNote.show();
                return;
            }
            this._freeHueyVram();
        });
    }

    _releaseGamingOllama() {
        const session = this._session;
        const finish = note => {
            if (this._session !== session)
                return;
            this._gamingJob = null;
            this._gamingNote.text = note;
            this._refreshMemory();
            this._refreshModels();
            this._renderModels();
        };
        const unavailable = 'Ollama release not confirmed';
        try {
            const job = Gio.Subprocess.new(['/usr/bin/timeout', '-k', '1s', '7s',
                '/usr/bin/python3', '-c', GAMING_RELEASE],
                Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE);
            this._gamingJob = job;
            job.communicate_utf8_async(null, null, (proc, res) => {
                let note = unavailable;
                try {
                    const [, stdout] = proc.communicate_utf8_finish(res);
                    if (proc.get_successful()) {
                        const value = JSON.parse(stdout);
                        if (typeof value === 'string')
                            note = value;
                    }
                } catch (_) {}
                finish(note);
            });
        } catch (_) {
            finish(unavailable);
        }
    }

    _syncGamingMode() {
        const active = this._modeFile.query_exists(null);
        if (active === this._gamingMode)
            return;
        this._gamingMode = active;
        this._gamingButton.label = active ? 'Gaming Mode: On' : 'Gaming Mode';
        this._gamingNote.visible = active;
        if (this._gamingFree)
            this._gamingFree.visible = active;
        this._renderModels();
    }

    _freeHueyVram() {
        const session = this._session;
        this._purgeArmed = false;
        this._purgeWorking = true;
        this._mutation = 'purge';
        this._readEpoch++;
        this._workloadJob = null;
        this._clearFollowUntil = 0;
        for (const m of Object.values(this._rows)) {
            // A read from before the clear cannot tell us what is loaded afterward.
            m.job = null;
            m.notice = '';
            m.data = {state: 'unknown', label: 'Checking…'};
        }
        this._purgeButton.label = 'Clearing…';
        this._purgeButton.reactive = false;
        this._purgeNote.hide();
        this._renderModels();
        const finish = data => {
            if (this._session !== session)
                return;
            this._purgeWorking = false;
            this._mutation = null;
            this._purgeButton.label = 'Clear VRAM';
            this._purgeButton.reactive = true;
            this._clearPriorNote = data.note || '';
            this._clearFollowUntil = GLib.get_monotonic_time() + 20_000_000;
            this._purgeNote.text = 'Verifying current model state…';
            this._purgeNote.show();
            this._renderModels();
            this._refreshMemory();
            this._refreshModels();
        };
        const error = {memory: 'Could not verify unload'};
        try {
            const job = Gio.Subprocess.new(['/usr/bin/timeout', '-k', '2s', '290s',
                '/usr/bin/python3', this.dir.get_child('free-vram.py').get_path(), '--confirmed'],
                Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE);
            job.communicate_utf8_async(null, null, (proc, res) => {
                let data = error;
                try {
                    const [, stdout] = proc.communicate_utf8_finish(res);
                    if (proc.get_successful())
                        data = JSON.parse(stdout);
                } catch (_) {}
                finish(data);
            });
        } catch (_) {
            finish(error);
        }
    }

    _updateClearReport() {
        if (!this._clearFollowUntil)
            return;
        const states = Object.values(this._rows).map(m => m.data.state);
        const embedding = Object.hasOwn(this._rows.qwen.data, 'embedding_vram');
        if (states.every(state => state === 'off') && !embedding) {
            this._purgeNote.text = 'Managed Huey models are off.';
            this._clearFollowUntil = 0;
        } else if (GLib.get_monotonic_time() >= this._clearFollowUntil) {
            this._purgeNote.text = this._clearPriorNote ?
                'Clear not fully verified.\n' + this._clearPriorNote :
                'Clear not fully verified. Check the model rows.';
            this._clearFollowUntil = 0;
        }
    }

    _addModel(menu, key, name) {
        const row = new PopupMenu.PopupSwitchMenuItem(name, false);
        const info = new St.Label({text: '', y_align: Clutter.ActorAlign.CENTER,
            style: 'font-size: 0.85em; color: #c4c4c4;'});
        row.insert_child_at_index(info, row.get_n_children() - 1);
        menu.addMenuItem(row);
        const retry = menu.addAction(name, () => {
            const m = this._rows[key];
            this._request(key, m.data.action === 'start' ? 'start' : 'status');
        });
        const retryText = new St.Label({text: '', x_expand: true,
            x_align: Clutter.ActorAlign.END, y_align: Clutter.ActorAlign.CENTER,
            style: 'color: #86f986; font-size: 0.9em;'});
        retry.add_child(retryText);
        const detail = new PopupMenu.PopupMenuItem('', {reactive: false, can_focus: false});
        detail.label.set_style('font-size: 0.85em;');
        menu.addMenuItem(detail);
        const m = {row, info, detail, retry, retryText, name,
            data: {state: 'unknown', label: 'Checking…'}};
        row.connect('toggled', (_row, on) => {
            const prior = m.data.state;
            if (m.syncing || m.clickQueued || this._mutation ||
                (m.job && m.activeAction !== 'status') ||
                (on ? prior !== 'off' : prior !== 'on') ||
                (on && this._gamingMode))
                return;
            const session = this._session;
            m.clickQueued = true;
            GLib.idle_add(GLib.PRIORITY_DEFAULT_IDLE, () => {
                m.clickQueued = false;
                if (this._session === session && m.data.state === prior) {
                    const action = on ? 'load' : 'unload';
                    console.log(`huey-vram: clicked ${key} ${action}`);
                    this._request(key, action);
                }
                return GLib.SOURCE_REMOVE;
            });
        });
        return m;
    }

    _renderModels() {
        this._gamingButton.reactive = !this._mutation && !this._gamingJob;
        const qwen = this._rows.qwen.data;
        const present = Object.hasOwn(qwen, 'embedding_vram');
        const bytes = qwen.embedding_vram;
        this._embeddingRow.visible = present;
        if (present) {
            const label = bytes === 0 ? 'Loaded · no VRAM reported' :
                Number.isFinite(bytes) ? Math.round(bytes / 1048576) + ' MiB VRAM' :
                'Loaded · VRAM unknown';
            this._embeddingRow.label.text = 'EmbeddingGemma · ' + label;
        }
        for (const m of Object.values(this._rows)) {
            const view = modelView(m);
            m.syncing = true;
            try {
                const on = m.data.state === 'on';
                if (!m.clickQueued && !m.row._switch?._dragging && m.row.state !== on)
                    m.row.setToggleState(on);
                m.row.setSensitive(view.known && !this._mutation && (!m.job || m.activeAction === 'status') &&
                    (!this._gamingMode || m.data.state === 'on'));
            } finally {
                m.syncing = false;
            }
            m.info.text = m.busy || (view.known ? (view.info ||
                (m.data.state === 'on' ? 'On' : 'Off')) : 'Checking…');
            m.info.visible = Boolean(m.info.text);
            m.row.visible = !view.action;
            m.retry.visible = Boolean(view.action);
            m.retryText.text = view.action;
            m.retry.accessible_name = m.name + ': ' + view.action;
            m.retry.setSensitive(Boolean(view.action) && !this._mutation && !m.job &&
                (!this._gamingMode || m.data.action !== 'start'));
            m.detail.label.text = view.detail;
            m.detail.visible = Boolean(view.detail);
        }
    }

    _showWorkloads(data) {
        const view = workloadView(data);
        const key = JSON.stringify(view);
        if (this._workloadKey === key)
            return;
        this._workloadKey = key;
        this._inventoryStatus.text = view.summary;
        this._modelInventory.menu.removeAll();
        for (const label of view.rows)
            this._modelInventory.menu.addMenuItem(new PopupMenu.PopupMenuItem(label,
                {reactive: false, can_focus: false}));
        this._comfyStatus.text = view.comfy;
    }

    _refreshWorkloads() {
        if (this._workloadJob)
            return;
        const session = this._session;
        const epoch = this._readEpoch;
        try {
            const job = Gio.Subprocess.new(['/usr/bin/timeout', '4s', '/usr/bin/python3',
                this.dir.get_child('workload-status.py').get_path()],
                Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE);
            this._workloadJob = job;
            job.communicate_utf8_async(null, null, (proc, res) => {
                let data = null;
                try {
                    const [, stdout] = proc.communicate_utf8_finish(res);
                    if (proc.get_successful())
                        data = JSON.parse(stdout);
                } catch (_) {}
                if (this._session !== session || epoch !== this._readEpoch)
                    return;
                this._workloadJob = null;
                this._showWorkloads(data);
            });
        } catch (_) {
            this._workloadJob = null;
            this._showWorkloads(null);
        }
    }

    _refreshModels() {
        this._syncGamingMode();
        this._lastPoll = GLib.get_monotonic_time();
        this._refreshWorkloads();
        if (!this._mutation)
            for (const key of Object.keys(this._rows))
                this._request(key, 'status');
    }

    _request(key, action) {
        this._syncGamingMode();
        const m = this._rows[key];
        if ((m.job && (action === 'status' || m.activeAction !== 'status')) || this._mutation ||
            (this._gamingMode && (action === 'load' || action === 'start')))
            return;
        const session = this._session;
        const mutating = action !== 'status';
        const epoch = this._readEpoch;
        const requestId = (m.requestId ?? 0) + 1;
        m.requestId = requestId;
        m.activeAction = action;
        if (mutating) {
            this._clearFollowUntil = 0;
            this._purgeNote.hide();
            this._mutation = key;
            m.busy = {load: 'Loading…', unload: 'Unloading…', start: 'Starting…'}[action];
            m.notice = '';
        }
        const finish = data => {
            if (this._session !== session || m.requestId !== requestId || (!mutating && epoch !== this._readEpoch))
                return;
            m.job = null;
            m.activeAction = null;
            m.busy = null;
            if (mutating) {
                this._mutation = null;
                m.notice = data.notice ?? '';
                this._refreshMemory();
            }
            m.data = data;
            this._renderModels();
            this._updateClearReport();
        };
        const unavailable = {state: 'unknown', label: 'Status unavailable', action: 'status'};
        try {
            const job = new Gio.Subprocess({
                argv: [...(mutating ? [] : ['/usr/bin/timeout', '-k', '1s', '10s']),
                    '/usr/bin/python3', this.dir.get_child(key === 'kokoro' ? 'kokoro-voice.py' : 'panel-backend.py').get_path(), ...(key === 'kokoro' ? [action] : [key, action])],
                flags: Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE,
            });
            job.init(null);
            m.job = job;
            this._renderModels();
            job.communicate_utf8_async(null, null, (proc, res) => {
                if (this._session !== session)
                    return;
                let data = unavailable;
                try {
                    const [, stdout] = proc.communicate_utf8_finish(res);
                    if (proc.get_successful())
                        data = JSON.parse(stdout);
                } catch (_) {}
                finish(data);
            });
        } catch (_) {
            finish(unavailable);
        }
    }

    _displayMemory(used, total, tempC, free) {
        this._gamingFree.text = Number.isFinite(free) && free >= 0 ?
            (free / 1024).toFixed(1) + ' GiB VRAM free' : 'Free VRAM unavailable';
        this._coreC = tempC;
        this._paintThermals();
        const ok = Number.isFinite(used) && Number.isFinite(total) && total > 0 && used >= 0;
        const ratio = ok ? Math.min(1, used / total) : 0;
        const full = Math.floor(ratio * this._barCells.length);
        this._barPercent.text = ok ? Math.round(100 * ratio) + '%' : '—';
        this._barCells.forEach((cell, i) => {
            cell.set_style('width: 6px; height: 8px; border-radius: 2px; background-color: ' +
                (i < full ? '#86f986' : '#325036') + ';');
        });
        const detailFull = Math.floor(ratio * this._detailCells.length);
        this._detailCells.forEach((cell, i) => cell.set_style(
            'height: 4px; border-radius: 2px; background-color: ' +
            (i < detailFull ? '#86f986' : 'rgba(134,249,134,0.19)') + ';'));
        this._capacity.text = ok ? (used/1024).toFixed(1) + ' / ' +
            (total/1024).toFixed(0) + ' GiB' : 'VRAM —';
    }

    _paintThermals() {
        const core = thermalState(this._coreC);
        const memory = hbmState(this._hbm?.temp, this._hbm?.max);
        this._temperature.text = core.detail.replace(/^GPU core · /, 'Core ').replace('GPU core temperature unavailable', 'Core —');
        this._temperature.set_style('color: ' + core.color + ';');
        this._memoryTemperature.text = (memory.rank ? memory.detail :
            memory.detail.replace(/ · max [0-9]+°C$/, '')).replace(/^HBM · /, 'HBM ').replace('HBM temperature unavailable', 'HBM —');
        this._memoryTemperature.set_style('color: ' + memory.color + ';');
        const coreRank = !core.badge ? 0 : this._coreC >= 80 ? 2 : 1;
        const heat = memory.rank > coreRank ? memory : core;
        this._heatBadge.text = heat.badge;
        this._heatBadge.set_style('color: ' + heat.color + '; font-weight: bold;');
        this._heatBadge.visible = Boolean(heat.badge);
    }

    _refreshHbm() {
        if (this._hbmJob)
            return;
        const session = this._session;
        const now = GLib.get_monotonic_time();
        if (this._lastHbm && now - this._lastHbm < 8_000_000)
            return;
        this._lastHbm = now;
        try {
            const job = Gio.Subprocess.new(['/usr/bin/timeout', '-k', '1s', '5s',
                '/usr/bin/nvidia-smi', '-q', '-d', 'TEMPERATURE'],
                Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE);
            this._hbmJob = job;
            job.communicate_utf8_async(null, null, (proc, res) => {
                if (this._session !== session)
                    return;
                this._hbmJob = null;
                this._hbm = {};
                try {
                    const [, stdout] = proc.communicate_utf8_finish(res);
                    if (proc.get_successful())
                        this._hbm = readHbm(stdout);
                } catch (_) {}
                this._paintThermals();
            });
        } catch (_) {
            this._hbmJob = null;
            this._hbm = {};
            this._paintThermals();
        }
    }

    _refreshMemory() {
        if (this._gpuJob)
            return;
        const session = this._session;
        try {
            const job = Gio.Subprocess.new(['/usr/bin/timeout', '-k', '1s', '4s', '/usr/bin/nvidia-smi',
                '--query-gpu=name,memory.used,memory.total,temperature.gpu,memory.free', '--format=csv,noheader,nounits'],
                Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE);
            this._gpuJob = job;
            job.communicate_utf8_async(null, null, (proc, res) => {
                if (this._session !== session)
                    return;
                this._gpuJob = null;
                let used, total, tempC, free;
                try {
                    const [, stdout] = proc.communicate_utf8_finish(res);
                    const row = proc.get_successful() ? stdout.split('\n').find(s => s.includes('V100')) : null;
                    if (row)
                        [, used, total, tempC, free] = row.split(',').map(s => Number.parseFloat(s.trim()));
                } catch (_) {}
                this._displayMemory(used, total, tempC, free);
            });
        } catch (_) {
            this._gpuJob = null;
            this._displayMemory();
        }
    }

    disable() {
        this._session = null;
        if (this._timer)
            GLib.source_remove(this._timer);
        this._timer = 0;
        // Already requested actions can finish; their callbacks no longer touch GNOME actors.
        this._gpuJob = null;
        this._mutation = null;
        this._indicator?.destroy();
        this._heatBadge = this._temperature = this._memoryTemperature = null;
        this._barCells = this._barPercent = null;
        this._hbmJob = this._hbm = null;
        this._coreC = undefined;
        this._embeddingRow = null;
        this._workloadJob = this._modelInventory = this._inventoryStatus = this._comfyStatus = null;
        this._detailCells = null;
        this._modeFile = null;
        this._gamingButton = this._gamingNote = this._gamingFree = this._gamingJob = null;
        this._indicator = this._label = this._rows = this._capacity = null;
    }
}
