(function () {
  const state = {
    workspaceId: null,
    summary: null,
    conversation: null,
    voiceEnabled: true,
    voicePreferenceStored: false,
    lastAudioTurnId: null,
    refreshing: false,
    recentWorkspaces: [],
  };

  const uploadInput = document.getElementById('pdf-upload');
  const uploadCard = document.getElementById('upload-card');
  const uploadStatus = document.getElementById('upload-status');
  const recentWorkspacesSection = document.getElementById('recent-workspaces-section');
  const recentWorkspacesList = document.getElementById('recent-workspaces');
  const conversationShell = document.getElementById('conversation-shell');
  const preparingCard = document.getElementById('preparing-card');
  const reportReadyCard = document.getElementById('report-ready-card');
  const reportReadyTitle = document.getElementById('report-ready-title');
  const reportReadyCopy = document.getElementById('report-ready-copy');
  const reportActions = document.getElementById('report-actions');
  const packetStatus = document.getElementById('packet-status');
  const progressLine = document.getElementById('progress-line');
  const phaseLabel = document.getElementById('phase-label');
  const currentLabel = document.getElementById('current-label');
  const progressCopy = document.getElementById('progress-copy');
  const transcript = document.getElementById('transcript');
  const turnInput = document.getElementById('turn-input');
  const sendButton = document.getElementById('send-button');
  const composerStatus = document.getElementById('composer-status');
  const voiceToggle = document.getElementById('voice-toggle');
  const stopButton = document.getElementById('stop-button');
  const assistantAudio = document.getElementById('assistant-audio');
  const whyButton = document.getElementById('why-button');
  const leftButton = document.getElementById('left-button');
  const repeatButton = document.getElementById('repeat-button');
  const resetButton = document.getElementById('reset-button');
  const detailsButton = document.getElementById('details-button');
  const exportsButton = document.getElementById('exports-button');
  const detailsSheet = document.getElementById('details-sheet');
  const detailsClose = document.getElementById('details-close');
  const packetSummary = document.getElementById('packet-summary');
  const issueSummary = document.getElementById('issue-summary');
  const answerSummary = document.getElementById('answer-summary');
  const factorSummary = document.getElementById('factor-summary');
  const exportSummary = document.getElementById('export-summary');
  const artifactSummary = document.getElementById('artifact-summary');
  const LOCAL_STATE_KEY = 'ourbox-compass-local-state-v2';
  const DEFAULT_UPLOAD_STATUS = 'No packet loaded yet.';
  const DEFAULT_COMPOSER_STATUS = 'Type your answer or use your keyboard dictation.';

  let scratchState = null;
  let localPersistenceReady = false;

  async function json(url, options) {
    const response = await fetch(
      url,
      Object.assign({ headers: { 'Content-Type': 'application/json' } }, options || {})
    );
    if (!response.ok) {
      throw new Error(await response.text());
    }
    return response.json();
  }

  function storage() {
    try {
      return window.localStorage;
    } catch (_error) {
      return null;
    }
  }

  function clearPersistedState() {
    const target = storage();
    if (!target) return;
    scratchState = null;
    target.removeItem(LOCAL_STATE_KEY);
  }

  function readStoredLocalState() {
    const target = storage();
    if (!target) return null;
    const raw = target.getItem(LOCAL_STATE_KEY);
    if (!raw) return null;
    try {
      const payload = JSON.parse(raw);
      if (!payload || payload.version !== 2) {
        target.removeItem(LOCAL_STATE_KEY);
        return null;
      }
      return payload;
    } catch (_error) {
      target.removeItem(LOCAL_STATE_KEY);
      return null;
    }
  }

  function loadLocalPreferences() {
    scratchState = readStoredLocalState();
    if (!scratchState) return null;
    if (typeof scratchState.voiceEnabled === 'boolean') {
      state.voiceEnabled = scratchState.voiceEnabled;
      state.voicePreferenceStored = true;
    }
    return scratchState;
  }

  function currentAssistantTurnId() {
    const session = (state.conversation && state.conversation.session) || {};
    if (session.last_assistant_turn_id) return session.last_assistant_turn_id;
    const turn = lastAssistantTurn();
    return turn ? turn.id : null;
  }

  function saveLocalState() {
    if (!localPersistenceReady) return;
    const target = storage();
    if (!target) return;

    const payload = {
      version: 2,
      voiceEnabled: state.voiceEnabled,
      detailsOpen: !detailsSheet.classList.contains('hidden'),
    };
    const anchor = currentAssistantTurnId();
    const draftText = turnInput.value;
    if (state.workspaceId && draftText.trim() && anchor) {
      payload.draft = {
        workspaceId: state.workspaceId,
        assistantTurnId: anchor,
        text: draftText,
      };
    }

    scratchState = payload;
    try {
      target.setItem(LOCAL_STATE_KEY, JSON.stringify(payload));
    } catch (_error) {
      // Ignore local persistence failures; the live session still works.
    }
  }

  function restoreAnchoredDraft() {
    turnInput.value = '';
    const draft = scratchState && scratchState.draft;
    if (!draft || !state.workspaceId) return false;
    const currentAnchor = currentAssistantTurnId();
    if (!currentAnchor) return false;
    if (draft.workspaceId !== state.workspaceId || draft.assistantTurnId !== currentAnchor) {
      return false;
    }
    turnInput.value = typeof draft.text === 'string' ? draft.text : '';
    return Boolean(turnInput.value);
  }

  function formatTimestamp(value) {
    if (!value) return 'Unknown activity';
    const stamp = new Date(value);
    if (Number.isNaN(stamp.getTime())) return value;
    return stamp.toLocaleString([], {
      month: 'short',
      day: 'numeric',
      hour: 'numeric',
      minute: '2-digit',
    });
  }

  function applyServerSnapshot(snapshot, statusMessage) {
    state.summary = snapshot || null;
    state.workspaceId = snapshot && snapshot.workspace ? snapshot.workspace.workspace_id : null;
    state.conversation = (snapshot && snapshot.conversation) || null;
    if (!state.voicePreferenceStored && state.conversation && typeof state.conversation.voice_playback_default === 'boolean') {
      state.voiceEnabled = state.conversation.voice_playback_default;
    }
    const restoredDraft = restoreAnchoredDraft();
    render();
    if (restoredDraft) {
      composerStatus.textContent = 'Draft restored from this browser.';
    } else if (statusMessage) {
      composerStatus.textContent = statusMessage;
    }
  }

  async function refreshWorkspace(workspaceId) {
    if (!workspaceId || state.refreshing) return;
    state.refreshing = true;
    try {
      const [summary, conversation] = await Promise.all([
        json(`/api/compass/workspaces/${workspaceId}/summary`),
        json(`/api/compass/workspaces/${workspaceId}/conversation`),
      ]);
      summary.conversation = conversation;
      applyServerSnapshot(summary);
      try {
        await ensureAssistantAudio();
      } catch (error) {
        composerStatus.textContent = `Voice playback unavailable: ${String(error)}`;
      }
    } finally {
      state.refreshing = false;
    }
  }

  async function loadBootstrap() {
    const payload = await json('/api/compass/bootstrap');
    state.recentWorkspaces = payload.recent_workspaces || [];
    if (payload.active_workspace) {
      applyServerSnapshot(payload.active_workspace, 'Resumed from the server.');
      if (scratchState && scratchState.detailsOpen) {
        toggleDetails(true);
      }
      return;
    }
    clearCurrentWorkspaceView();
    uploadStatus.textContent = state.recentWorkspaces.length
      ? 'No active session. Resume a recent session or upload a new packet.'
      : DEFAULT_UPLOAD_STATUS;
    render();
  }

  async function resumeWorkspace(workspaceId) {
    uploadStatus.textContent = 'Resuming session...';
    const payload = await json('/api/compass/active-workspace', {
      method: 'POST',
      body: JSON.stringify({ workspace_id: workspaceId }),
    });
    state.recentWorkspaces = payload.recent_workspaces || [];
    if (payload.active_workspace) {
      applyServerSnapshot(payload.active_workspace, 'Session resumed from the server.');
      if (scratchState && scratchState.detailsOpen) {
        toggleDetails(true);
      }
    }
  }

  function lastAssistantTurn() {
    const turns = (state.conversation && state.conversation.transcript) || [];
    for (let index = turns.length - 1; index >= 0; index -= 1) {
      if (turns[index].role === 'assistant') return turns[index];
    }
    return null;
  }

  function setSpeaking(active) {
    stopButton.disabled = !active;
  }

  function renderRecentWorkspaces() {
    const hasWorkspace = Boolean(state.summary && state.summary.workspace && state.summary.workspace.workspace_id);
    recentWorkspacesList.replaceChildren();
    recentWorkspacesSection.classList.toggle('hidden', hasWorkspace || !state.recentWorkspaces.length);
    if (hasWorkspace || !state.recentWorkspaces.length) {
      return;
    }
    state.recentWorkspaces.forEach(function (workspace) {
      const item = document.createElement('article');
      item.className = 'recent-workspace-item';

      const meta = document.createElement('div');
      meta.className = 'recent-workspace-meta';
      meta.innerHTML = [
        `<strong>${workspace.name || workspace.workspace_id}</strong>`,
        `<span class="muted">${workspace.packet_title || 'Untitled packet'}</span>`,
        `<span class="muted">Last activity ${formatTimestamp(workspace.last_activity_at)}</span>`,
        `<span class="muted">${workspace.completed ? 'Completed report available' : 'In progress'} • ${workspace.export_count || 0} exports</span>`,
      ].join('');

      const actions = document.createElement('div');
      actions.className = 'recent-workspace-actions';
      const button = document.createElement('button');
      button.className = 'chip-button';
      button.type = 'button';
      button.textContent = 'Resume';
      button.addEventListener('click', function () {
        resumeWorkspace(workspace.workspace_id).catch(function (error) {
          uploadStatus.textContent = String(error);
        });
      });
      actions.appendChild(button);

      item.appendChild(meta);
      item.appendChild(actions);
      recentWorkspacesList.appendChild(item);
    });
  }

  function renderTranscript() {
    const turns = (state.conversation && state.conversation.transcript) || [];
    transcript.replaceChildren();
    turns.forEach((turn) => {
      const bubble = document.createElement('article');
      bubble.className = `bubble bubble-${turn.role}`;
      const meta = document.createElement('div');
      meta.className = 'bubble-meta';
      meta.textContent = turn.role === 'assistant' ? 'Compass' : 'You';
      const copy = document.createElement('p');
      copy.className = 'bubble-copy';
      copy.textContent = turn.text;
      bubble.appendChild(meta);
      bubble.appendChild(copy);
      if (turn.audio_url) {
        const play = document.createElement('button');
        play.className = 'bubble-audio';
        play.type = 'button';
        play.textContent = 'Play reply';
        play.addEventListener('click', function () {
          playAudio(turn.audio_url, turn.id);
        });
        bubble.appendChild(play);
      }
      transcript.appendChild(bubble);
    });
    transcript.scrollTop = transcript.scrollHeight;
  }

  function renderProgress() {
    const progress = (state.conversation && state.conversation.progress) || null;
    const currentNode = (state.conversation && state.conversation.current_node) || null;
    if (!progress || !currentNode) {
      phaseLabel.textContent = 'Waiting';
      currentLabel.textContent = 'Preparing your conversation…';
      progressLine.textContent = 'Phase 1 of 4';
      progressCopy.textContent = 'Upload a packet to begin.';
      return;
    }
    phaseLabel.textContent = progress.current_phase_label;
    currentLabel.textContent = currentNode.label;
    progressLine.textContent = `Phase ${progress.phase_index} of ${progress.phase_count} • ${progress.remaining_count} of ${progress.total_count} left`;
    progressCopy.textContent = `Answered ${progress.answered_count} of ${progress.total_count}. Remaining ${progress.remaining_count}. ${currentNode.why_this_matters}`;
  }

  function renderDetails() {
    const summary = state.summary || {};
    const packet = summary.packet || {};
    packetSummary.innerHTML = [
      `<p><strong>${packet.packet_title || 'No packet loaded yet.'}</strong></p>`,
      `<p>${packet.filename || 'No file yet'} • ${packet.page_count || 0} pages</p>`,
      `<p>${(summary.contests || []).length} contests • ${(summary.issues || []).length} issues</p>`,
    ].join('');

    issueSummary.replaceChildren();
    (summary.issues || []).forEach((issue) => {
      const item = document.createElement('div');
      item.className = 'stack-item';
      item.innerHTML = `<strong>${issue.label}</strong><p>${issue.summary || 'No summary'}</p>`;
      issueSummary.appendChild(item);
    });
    if (!(summary.issues || []).length) {
      issueSummary.textContent = 'No packet-derived issues yet.';
    }

    answerSummary.replaceChildren();
    const answers = ((summary.profile || {}).answers) || [];
    answers.forEach((answer) => {
      const item = document.createElement('div');
      item.className = 'stack-item';
      item.innerHTML = `<strong>${answer.label}</strong><p>${answer.preference} • weight ${answer.weight} • red line ${answer.red_line ? 'yes' : 'no'}</p>`;
      answerSummary.appendChild(item);
    });
    if (!answers.length) {
      answerSummary.textContent = 'No explicit answers captured yet.';
    }

    factorSummary.replaceChildren();
    (summary.notes || []).forEach((note) => {
      const item = document.createElement('div');
      item.className = 'stack-item';
      item.innerHTML = `<strong>${note.label}</strong><p>${note.text || ''}</p><p class="muted">${note.evidence_state}</p>`;
      factorSummary.appendChild(item);
    });
    if (!(summary.notes || []).length) {
      factorSummary.textContent = 'No extra factors captured yet.';
    }

    exportSummary.replaceChildren();
    (summary.exports || []).forEach((exp) => {
      const link = document.createElement('a');
      link.className = 'stack-item export-link';
      link.href = exp.url;
      link.download = exp.name;
      link.textContent = exp.name;
      exportSummary.appendChild(link);
    });
    if (!(summary.exports || []).length) {
      exportSummary.textContent = 'No exports yet.';
    }

    artifactSummary.textContent = JSON.stringify((summary.artifact_summary || {}).artifact_counts || {}, null, 2);
  }

  function renderMainExports() {
    const summary = state.summary || {};
    const exports = Array.isArray(summary.exports) ? summary.exports.slice() : [];
    const conversation = state.conversation || {};
    const session = conversation.session || {};
    const progress = conversation.progress || {};

    reportActions.replaceChildren();
    reportReadyCard.classList.toggle('hidden', exports.length === 0);
    if (!exports.length) {
      return;
    }

    reportReadyTitle.textContent = session.completed ? 'Your report is ready' : 'Current exports are ready';
    reportReadyCopy.textContent = progress.report_ready || session.completed
      ? 'Tap PDF or DOCX to open or download them now. They also remain available under Details.'
      : 'Current exports are available below. Tap PDF or DOCX to open or download them.';

    exports
      .slice()
      .sort(function (left, right) {
        return left.name.localeCompare(right.name);
      })
      .forEach(function (exp) {
        const link = document.createElement('a');
        const isPdf = /\.pdf$/i.test(exp.name);
        link.className = isPdf ? 'primary-button export-action' : 'ghost-button export-action';
        link.href = exp.url;
        link.download = exp.name;
        link.textContent = isPdf ? 'Download PDF' : (/\.docx$/i.test(exp.name) ? 'Download DOCX' : exp.name);
        reportActions.appendChild(link);
      });
  }

  function clearCurrentWorkspaceView() {
    assistantAudio.pause();
    assistantAudio.currentTime = 0;
    state.workspaceId = null;
    state.summary = null;
    state.conversation = null;
    state.lastAudioTurnId = null;
    state.refreshing = false;
    uploadInput.value = '';
    turnInput.value = '';
    uploadStatus.textContent = DEFAULT_UPLOAD_STATUS;
    composerStatus.textContent = DEFAULT_COMPOSER_STATUS;
    setSpeaking(false);
    detailsSheet.classList.add('hidden');
    detailsButton.setAttribute('aria-expanded', 'false');
  }

  function render() {
    const hasWorkspace = Boolean(state.summary && state.summary.workspace && state.summary.workspace.workspace_id);
    uploadCard.classList.toggle('hidden', hasWorkspace);
    conversationShell.classList.toggle('hidden', !hasWorkspace);
    preparingCard.classList.toggle('hidden', !hasWorkspace || Boolean(state.conversation));
    if (hasWorkspace) {
      state.workspaceId = state.summary.workspace.workspace_id;
      packetStatus.textContent = `Packet loaded • ${(state.summary.packet || {}).packet_title || 'Untitled packet'}`;
    }
    renderRecentWorkspaces();
    renderProgress();
    renderMainExports();
    renderTranscript();
    renderDetails();
    sendButton.disabled = !hasWorkspace;
    resetButton.disabled = !hasWorkspace;
    detailsButton.disabled = !hasWorkspace;
    exportsButton.disabled = !hasWorkspace;
    voiceToggle.setAttribute('aria-pressed', state.voiceEnabled ? 'true' : 'false');
    voiceToggle.textContent = state.voiceEnabled ? 'Voice on' : 'Voice off';
    exportsButton.textContent = (state.summary && state.summary.exports && state.summary.exports.length) ? 'Exports ready' : 'Exports';
    saveLocalState();
  }

  async function handleUpload(file) {
    if (!file) return;
    if (!file.size) {
      uploadStatus.textContent = 'That PDF arrived empty on this device. Download it locally first, then try again.';
      return;
    }
    uploadStatus.textContent = 'Preparing your conversation...';
    const form = new FormData();
    form.set('file', file);
    form.set('workspace_name', file.name.replace(/\.pdf$/i, ''));
    const response = await fetch('/api/compass/workspaces/upload', { method: 'POST', body: form });
    if (!response.ok) {
      uploadStatus.textContent = await response.text();
      return;
    }
    applyServerSnapshot(await response.json(), 'Compass is ready for your first answer.');
    await ensureAssistantAudio();
  }

  async function sendTurn(text) {
    if (!state.workspaceId || !text.trim()) return;
    const previousExportCount = ((state.summary && state.summary.exports) || []).length;
    composerStatus.textContent = 'Sending...';
    turnInput.value = '';
    saveLocalState();
    const conversation = await json(`/api/compass/workspaces/${state.workspaceId}/conversation/turns`, {
      method: 'POST',
      body: JSON.stringify({ text: text.trim() }),
    });
    state.conversation = conversation;
    render();
    await refreshWorkspace(state.workspaceId);
    const nextExportCount = ((state.summary && state.summary.exports) || []).length;
    composerStatus.textContent = nextExportCount > previousExportCount
      ? 'Your report is ready below.'
      : 'Compass is ready for your next answer.';
  }

  async function ensureAssistantAudio() {
    if (!state.voiceEnabled || !state.workspaceId) return;
    const turn = lastAssistantTurn();
    if (!turn || state.lastAudioTurnId === turn.id) return;
    let audioUrl = turn.audio_url;
    if (!audioUrl) {
      const payload = await json(`/api/compass/workspaces/${state.workspaceId}/speech/synthesize`, {
        method: 'POST',
        body: JSON.stringify({
          text: turn.text,
          assistant_turn_id: turn.id,
          stem_hint: turn.node_id || turn.id,
        }),
      });
      audioUrl = payload.url;
    }
    if (audioUrl) {
      await playAudio(audioUrl, turn.id);
    }
  }

  async function playAudio(url, turnId) {
    try {
      assistantAudio.pause();
      assistantAudio.currentTime = 0;
      assistantAudio.src = url;
      state.lastAudioTurnId = turnId;
      setSpeaking(true);
      await assistantAudio.play();
    } catch (error) {
      composerStatus.textContent = `Audio playback failed: ${String(error)}`;
      setSpeaking(false);
    }
  }

  function stopActiveMedia() {
    assistantAudio.pause();
    assistantAudio.currentTime = 0;
    setSpeaking(false);
    composerStatus.textContent = 'Stopped.';
  }

  function toggleDetails(forceOpen) {
    const hasWorkspace = Boolean(state.summary && state.summary.workspace && state.summary.workspace.workspace_id);
    const nextOpen = typeof forceOpen === 'boolean' ? forceOpen : detailsSheet.classList.contains('hidden');
    if (!hasWorkspace && nextOpen) {
      return;
    }
    detailsSheet.classList.toggle('hidden', !nextOpen);
    detailsButton.setAttribute('aria-expanded', nextOpen ? 'true' : 'false');
    saveLocalState();
  }

  function handleShortcutTurn(text) {
    sendTurn(text).catch(function (error) {
      composerStatus.textContent = String(error);
    });
  }

  async function endCurrentSession() {
    if (!state.workspaceId) return;
    composerStatus.textContent = 'Stopping auto-resume for this session...';
    const payload = await json('/api/compass/active-workspace', { method: 'DELETE' });
    state.recentWorkspaces = payload.recent_workspaces || [];
    clearCurrentWorkspaceView();
    uploadStatus.textContent = 'Current session cleared. Resume a recent session or upload a new packet.';
    render();
  }

  uploadInput.addEventListener('change', function () {
    if (!uploadInput.files.length) return;
    handleUpload(uploadInput.files[0]).catch(function (error) {
      uploadStatus.textContent = String(error);
    });
  });

  sendButton.addEventListener('click', function () {
    sendTurn(turnInput.value).catch(function (error) {
      composerStatus.textContent = String(error);
    });
  });

  turnInput.addEventListener('keydown', function (event) {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      sendButton.click();
    }
  });

  turnInput.addEventListener('input', saveLocalState);

  whyButton.addEventListener('click', function () { handleShortcutTurn('Why are you asking me this?'); });
  leftButton.addEventListener('click', function () { handleShortcutTurn('How many questions are left?'); });
  repeatButton.addEventListener('click', function () { handleShortcutTurn('What was the question again?'); });
  resetButton.addEventListener('click', function () {
    if (!state.workspaceId) return;
    if (!window.confirm('Stop auto-resuming this session on this server and clear this browser draft? The workspace data will be kept.')) {
      return;
    }
    endCurrentSession().catch(function (error) {
      composerStatus.textContent = String(error);
    });
  });

  stopButton.addEventListener('click', stopActiveMedia);
  assistantAudio.addEventListener('ended', function () {
    setSpeaking(false);
  });

  voiceToggle.addEventListener('click', function () {
    state.voiceEnabled = !state.voiceEnabled;
    state.voicePreferenceStored = true;
    if (!state.voiceEnabled) {
      assistantAudio.pause();
      assistantAudio.currentTime = 0;
      setSpeaking(false);
    } else {
      ensureAssistantAudio().catch(function (error) {
        composerStatus.textContent = String(error);
      });
    }
    render();
  });

  detailsButton.addEventListener('click', function () { toggleDetails(); });
  exportsButton.addEventListener('click', function () { toggleDetails(true); });
  detailsClose.addEventListener('click', function () { toggleDetails(false); });
  detailsSheet.addEventListener('click', function (event) {
    if (event.target === detailsSheet) {
      toggleDetails(false);
    }
  });

  loadLocalPreferences();
  render();
  loadBootstrap()
    .catch(function (_error) {
      clearCurrentWorkspaceView();
      uploadStatus.textContent = 'Could not load the current session from the server. Upload a packet to start again.';
      render();
    })
    .finally(function () {
      localPersistenceReady = true;
      saveLocalState();
    });
})();
