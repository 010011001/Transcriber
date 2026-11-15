import { useState, useEffect, useCallback, useRef, useMemo } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { Brain, Plus, Trash2, Star, ChevronRight, Upload, Loader2, X, CheckSquare, Square, FileText, Lock, Globe, Pencil, Check } from 'lucide-react';
import { useToast } from '../contexts/ToastContext';
import { planGate } from '../lib/plans';
import { useAuth } from '../contexts/AuthContext';
import { assistantApi } from '../lib/assistant';
import type { CvSections } from '../lib/assistant';
import type {
  Profile,
  Knowledge,
  KnowledgeSection,
} from '../types/assistant';
import { SECTION_LABELS, SECTION_HINTS, SECTIONS_BY_MODE, MODE_LABELS } from '../types/assistant';
import type { ProfileMode } from '../types/assistant';
import { ASSISTANT_TEMPLATES } from '../lib/assistantTemplates';


// ── Helpers ───────────────────────────────────────────────────────

const PROFILE_NAME_MAX = 60;
const SECTION_CONTENT_MAX = 8000;

// Both Interview and Voice/Chat profiles can use the CV parser's fields.
const CV_SECTIONS: (keyof CvSections)[] = ['about_me', 'experience', 'skills', 'achievements', 'free_text'];

// ── Main page ─────────────────────────────────────────────────────

export default function Assistant() {
  const { showError, showSuccess, showInfo } = useToast();
  const { user } = useAuth();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();

  // AI Assistant (Live Coach) profile CRUD is available on ANY paid plan
  // (Starter/Creator/Pro) + active trial — the access_control.SERVICE_POLICY
  // live_coach row. (Live-session USAGE is full on Creator/Pro and 5
  // previews/week on Starter — enforced in the live WS, not here.) Mirror that
  // gate so the UI doesn't show a button that would 403 on click.
  const canAccessCoach = user?.access_summary?.live_coach ?? false;
  // Phrased against the plan they hold, not a generic "paid plan".
  const coachGate = planGate('live_coach', user?.subscription_tier);
  const lockedReason =
    'The AI Assistant is available on any paid plan (Starter, Creator, or Pro). Upgrade to unlock.';

  const [profiles, setProfiles] = useState<Profile[]>([]);
  const [loadingProfiles, setLoadingProfiles] = useState(true);
  const [selectedProfileId, setSelectedProfileId] = useState<string | null>(null);
  const selectedProfileRef = useRef(selectedProfileId);
  selectedProfileRef.current = selectedProfileId;
  const [knowledge, setKnowledge] = useState<Knowledge[]>([]);
  const [loadingKnowledge, setLoadingKnowledge] = useState(false);
  const [profileDraft, setProfileDraft] = useState<{ name: string; is_active: boolean }>({
    name: '',
    is_active: false,
  });
  const [showAddSectionMenu, setShowAddSectionMenu] = useState(false);
  // Which section was just created, so it opens straight into edit mode.
  const [justAddedSectionId, setJustAddedSectionId] = useState<string | null>(null);
  const [creatingTemplate, setCreatingTemplate] = useState<ProfileMode | null>(null);
  const sectionDrafts = useRef<Record<string, string>>({});

  // ── CV Upload state ────────────────────────────────────────────
  const [cvParsing, setCvParsing] = useState(false);
  const [cvPreview, setCvPreview] = useState<CvSections | null>(null);
  // Tracks which sections are checked in the preview (true = apply)
  const [cvChecked, setCvChecked] = useState<Record<keyof CvSections, boolean>>({
    about_me: true,
    experience: true,
    skills: true,
    achievements: true,
    free_text: true,
  });
  const [cvApplying, setCvApplying] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  // ── Load profiles ──────────────────────────────────────────────

  const loadProfiles = useCallback(async () => {
    setLoadingProfiles(true);
    try {
      const data = await assistantApi.listProfiles();
      setProfiles(data);
      if (!selectedProfileId && data.length > 0) {
        const requested = data.find((p) => p.id === searchParams.get('profile'));
        const modeProfiles = data.filter((p) => p.mode === searchParams.get('mode'));
        const activeFirst = requested || modeProfiles.find((p) => p.is_active) || modeProfiles[0]
          || (searchParams.get('mode') === 'voice' ? null : data.find((p) => p.is_active) || data[0]);
        setSelectedProfileId(activeFirst?.id || null);
      }
    } catch (e: any) {
      // A locked user gets a CORRECT 403 here. Surfacing it as "Failed to
      // load" put a red error banner next to the upgrade prompt, so the page
      // read as broken rather than as locked. Only real failures are shown.
      if (e?.response?.status !== 403) {
        showError('Failed to load AI Assistant profiles.');
      }
    } finally {
      setLoadingProfiles(false);
    }
  }, [selectedProfileId, searchParams, showError]);

  useEffect(() => {
    // Don't even ask when the plan doesn't include it — saves a guaranteed
    // 403 on every page load for free-tier visitors.
    if (!canAccessCoach) {
      setLoadingProfiles(false);
      return;
    }
    loadProfiles();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [canAccessCoach]);

  // ── Load knowledge ────────────────────────────────────────────

  useEffect(() => {
    setCvPreview(null);
    setShowAddSectionMenu(false);
    setKnowledge([]);
    if (!selectedProfileId) {
      setLoadingKnowledge(false);
      return;
    }
    let cancelled = false;
    setLoadingKnowledge(true);
    assistantApi
      .listKnowledge(selectedProfileId)
      .then((rows) => {
        if (cancelled) return;
        setKnowledge(rows);
        rows.forEach((r) => {
          sectionDrafts.current[r.id] = r.content;
        });
      })
      .catch(() => {
        if (cancelled) return;
        showError('Failed to load knowledge sections.');
        setKnowledge([]);
      })
      .finally(() => { if (!cancelled) setLoadingKnowledge(false); });
    return () => { cancelled = true; };
  }, [selectedProfileId, showError]);

  useEffect(() => {
    const p = profiles.find((x) => x.id === selectedProfileId);
    if (p) {
      setProfileDraft({ name: p.name, is_active: p.is_active });
    }
  }, [selectedProfileId, profiles]);

  // ── Profile CRUD ──────────────────────────────────────────────

  const handleCreateProfile = async (mode: ProfileMode) => {
    // Gate: profile CRUD needs any paid plan (live_coach = all paid tiers +
    // trial). Block client-side so the user gets a clear upgrade prompt instead
    // of a 403. The backend enforces the same policy; this is purely a UX shortcut.
    if (!canAccessCoach) {
      showError(lockedReason);
      return;
    }
    const label = MODE_LABELS[mode];
    const name = window.prompt(
      `Name your new ${mode} profile:`,
      `My ${label} Profile`
    );
    if (!name || !name.trim()) return;
    try {
      const created = await assistantApi.createProfile({ mode, name: name.trim() });
      setProfiles((prev) => [...prev, created]);
      setSelectedProfileId(created.id);
      showSuccess(`${label} profile created.`);
    } catch (e: any) {
      // 409: one profile per mode already exists (UI normally hides "New",
      // this guards races / stale state). Surface the backend message.
      const detail = e?.response?.data?.detail;
      showError(e?.response?.status === 409 && detail ? detail : 'Failed to create profile.');
    }
  };

  /** Create a profile pre-filled from a worked example.
   *
   * A blank knowledge base is why the assistant gives generic advice, so give
   * people something concrete to edit rather than an empty textarea. Sections
   * are created sequentially to keep sort_order stable; a partial failure still
   * leaves a usable profile, so we surface it rather than rolling back. */
  const handleCreateFromTemplate = async (mode: ProfileMode) => {
    if (!canAccessCoach) {
      showError(lockedReason);
      return;
    }
    const tpl = ASSISTANT_TEMPLATES[mode];
    setCreatingTemplate(mode);
    try {
      const created = await assistantApi.createProfile({ mode, name: tpl.name });
      let failed = 0;
      for (let i = 0; i < tpl.sections.length; i++) {
        const s = tpl.sections[i];
        try {
          await assistantApi.createKnowledge(created.id, {
            section: s.section,
            content: s.content,
            sort_order: i,
          });
        } catch {
          failed++;
        }
      }
      setProfiles((prev) => [...prev, created]);
      // Selecting it triggers the knowledge-loading effect, which picks up the
      // sections we just created — no explicit refetch needed here.
      setSelectedProfileId(created.id);
      if (failed > 0) {
        showError(`Example added, but ${failed} section(s) didn't save. You can add them by hand.`);
      } else {
        showSuccess(`${MODE_LABELS[mode]} example added — edit it to make it yours.`);
      }
    } catch (e: any) {
      const detail = e?.response?.data?.detail;
      showError(e?.response?.status === 409 && detail ? detail : 'Failed to add the example.');
    } finally {
      setCreatingTemplate(null);
    }
  };

  const handleSaveProfileMeta = async () => {
    if (!selectedProfileId) return;
    const trimmed = profileDraft.name.trim();
    if (!trimmed) { showError('Profile name cannot be empty.'); return; }
    if (trimmed.length > PROFILE_NAME_MAX) { showError(`Profile name is too long (max ${PROFILE_NAME_MAX} chars).`); return; }
    const current = profiles.find((p) => p.id === selectedProfileId);
    if (!current) return;
    const nameChanged = trimmed !== current.name;
    const activeChanged = profileDraft.is_active !== current.is_active;
    // This used to return silently, which is how pressing Save after editing
    // section text produced NO message at all: sections save on their own, so
    // there was nothing left for this button to do and it said so by saying
    // nothing. Silence after pressing Save reads as a broken button.
    if (!nameChanged && !activeChanged) {
      showInfo('Nothing to save — the name and status are unchanged.');
      return;
    }
    try {
      const updated = await assistantApi.updateProfile(selectedProfileId, {
        name: nameChanged ? trimmed : undefined,
        is_active: activeChanged ? profileDraft.is_active : undefined,
      });
      if (activeChanged && profileDraft.is_active) {
        await loadProfiles();
      } else {
        setProfiles((prev) => prev.map((p) => (p.id === updated.id ? updated : p)));
      }
      showSuccess('Profile updated.');
    } catch (e) {
      showError('Failed to save profile.');
    }
  };

  const handleDeleteProfile = async () => {
    if (!selectedProfileId) return;
    const current = profiles.find((p) => p.id === selectedProfileId);
    if (!current) return;
    if (!window.confirm(`Delete "${current.name}"? This removes all of its knowledge sections.`)) return;
    try {
      await assistantApi.deleteProfile(selectedProfileId);
      setProfiles((prev) => prev.filter((p) => p.id !== selectedProfileId));
      setSelectedProfileId(null);
      setKnowledge([]);
      setCvPreview(null);
      showSuccess('Profile deleted.');
    } catch (e) {
      showError('Failed to delete profile.');
    }
  };

  // ── Section CRUD ──────────────────────────────────────────────

  /** Returns whether it saved, so the editor knows to stay open on failure —
   *  closing it would throw away text someone just spent minutes writing. */
  const saveSectionContent = useCallback(
    async (knowledgeId: string, content: string): Promise<boolean> => {
      try {
        await assistantApi.updateKnowledge(knowledgeId, { content });
        setKnowledge((prev) =>
          prev.map((k) => (k.id === knowledgeId ? { ...k, content } : k))
        );
        sectionDrafts.current[knowledgeId] = content;
        return true;
      } catch {
        showError('Could not save that section. Your text is still here — try again.');
        return false;
      }
    },
    [showError]
  );

  const handleSectionSave = useCallback(
    async (knowledgeId: string, section: KnowledgeSection, content: string) => {
      const ok = await saveSectionContent(knowledgeId, content);
      if (ok) showSuccess(`${SECTION_LABELS[section]} saved.`);
      return ok;
    },
    [saveSectionContent, showSuccess]
  );

  const handleAddSection = async (section: KnowledgeSection) => {
    if (!selectedProfileId) return;
    setShowAddSectionMenu(false);
    try {
      const created = await assistantApi.createKnowledge(selectedProfileId, {
        section,
        content: '',
        sort_order: knowledge.length,
      });
      setKnowledge((prev) => [...prev, created]);
      sectionDrafts.current[created.id] = '';
      // A new section is empty, so there is nothing to read — open it straight
      // into edit mode rather than making them click Edit on a blank box.
      setJustAddedSectionId(created.id);
    } catch {
      showError('Failed to add section.');
    }
  };

  const handleDeleteSection = async (knowledgeId: string) => {
    if (!window.confirm('Delete this section?')) return;
    try {
      await assistantApi.deleteKnowledge(knowledgeId);
      setKnowledge((prev) => prev.filter((k) => k.id !== knowledgeId));
      delete sectionDrafts.current[knowledgeId];
    } catch {
      showError('Failed to delete section.');
    }
  };

  // ── CV Upload & Preview ───────────────────────────────────────

  const handleCvFile = async (file: File) => {
    if (!selectedProfileId || cvParsing || cvApplying || loadingKnowledge) return;
    const targetProfileId = selectedProfileId;
    const ext = file.name.split('.').pop()?.toLowerCase();
    if (ext !== 'pdf' && ext !== 'docx') {
      showError('Please upload a .pdf or .docx file.');
      return;
    }
    if (file.size > 5 * 1024 * 1024) {
      showError('File is too large. Maximum size is 5 MB.');
      return;
    }
    setCvParsing(true);
    setCvPreview(null);
    try {
      const sections = await assistantApi.parseCV(targetProfileId, file);
      if (selectedProfileRef.current !== targetProfileId) return;
      setCvPreview(sections);
      // Default: check only sections that have content
      setCvChecked({
        about_me: !!sections.about_me,
        experience: !!sections.experience,
        skills: !!sections.skills,
        achievements: !!sections.achievements,
        free_text: !!sections.free_text,
      });
    } catch (e: any) {
      if (selectedProfileRef.current !== targetProfileId) return;
      const msg = e?.response?.data?.detail || "Couldn't process this CV — please try again.";
      showError(msg);
    } finally {
      setCvParsing(false);
      // Reset file input so the same file can be re-uploaded
      if (fileInputRef.current) fileInputRef.current.value = '';
    }
  };

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    const file = e.dataTransfer.files[0];
    if (file) handleCvFile(file);
  };

  const handleApplyCv = async () => {
    if (!cvPreview || !selectedProfileId || cvApplying) return;
    const targetProfileId = selectedProfileId;
    setCvApplying(true);
    const errors: string[] = [];

    for (const section of CV_SECTIONS) {
      if (!cvChecked[section]) continue;
      const content = cvPreview[section];
      if (!content) continue;

      // Check if section already exists in knowledge
      const existing = knowledge.find((k) => k.section === section);
      try {
        if (existing) {
          const updated = await assistantApi.updateKnowledge(existing.id, { content });
          if (selectedProfileRef.current === targetProfileId) {
            setKnowledge((prev) => prev.map((k) => (k.id === existing.id ? updated : k)));
          }
          sectionDrafts.current[existing.id] = content;
        } else {
          const created = await assistantApi.createKnowledge(targetProfileId, {
            section,
            content,
            sort_order: knowledge.length,
          });
          if (selectedProfileRef.current === targetProfileId) setKnowledge((prev) => [...prev, created]);
          sectionDrafts.current[created.id] = content;
        }
      } catch {
        errors.push(SECTION_LABELS[section]);
      }
    }

    setCvApplying(false);
    if (selectedProfileRef.current !== targetProfileId) return;

    if (errors.length === 0) {
      showSuccess('CV sections applied to profile.');
      setCvPreview(null);
    } else {
      showError(`Failed to save: ${errors.join(', ')}`);
    }
  };

  // ── Derived UI state ──────────────────────────────────────────

  const selectedProfile = profiles.find((p) => p.id === selectedProfileId) || null;
  const availableSectionsToAdd: KnowledgeSection[] = useMemo(() => {
    if (!selectedProfile) return [];
    const used = new Set(knowledge.map((k) => k.section));
    return SECTIONS_BY_MODE[selectedProfile.mode].filter((s) => !used.has(s));
  }, [selectedProfile, knowledge]);

  const interviewProfiles = profiles.filter((p) => p.mode === 'interview');
  const salesProfiles = profiles.filter((p) => p.mode === 'sales');
  const discoveryProfiles = profiles.filter((p) => p.mode === 'discovery');
  const voiceProfiles = profiles.filter((p) => p.mode === 'voice');

  const isInterviewProfile = selectedProfile?.mode === 'interview';
  const isVoiceProfile = selectedProfile?.mode === 'voice';

  // ── Render ────────────────────────────────────────────────────

  return (
    <div className="max-w-6xl mx-auto px-4 py-8">
      {/* Header */}
      <div className="flex items-center justify-between mb-6">
        <div className="flex items-center gap-2">
          <Brain size={22} className="text-primary" />
          <h1 className="text-[22px] font-bold text-on-surface">Assistant Profiles</h1>
        </div>
        <p className="text-[12px] text-on-surface-variant hidden md:block">
          CVs, projects, and reference knowledge for coaching and chat
        </p>
      </div>

      {loadingProfiles ? (
        <div className="text-center text-on-surface-variant py-12">Loading…</div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-[260px_1fr] gap-6">
          {/* ── Left column: profile sidebar ──────────────────── */}
          <aside className="space-y-5">
            <ProfileGroup
              title="INTERVIEW"
              profiles={interviewProfiles}
              selectedId={selectedProfileId}
              onSelect={(id) => { setSelectedProfileId(id); setCvPreview(null); }}
              onCreate={() => handleCreateProfile('interview')}
              canAccessCoach={canAccessCoach}
              gate={coachGate}
              onUpgrade={() => navigate('/pricing')}
              onUseExample={() => handleCreateFromTemplate('interview')}
              creatingTemplate={creatingTemplate === 'interview'}
              exampleBlurb={ASSISTANT_TEMPLATES.interview.blurb}
            />
            <ProfileGroup
              title="SALES"
              profiles={salesProfiles}
              selectedId={selectedProfileId}
              onSelect={(id) => { setSelectedProfileId(id); setCvPreview(null); }}
              onCreate={() => handleCreateProfile('sales')}
              canAccessCoach={canAccessCoach}
              gate={coachGate}
              onUpgrade={() => navigate('/pricing')}
              onUseExample={() => handleCreateFromTemplate('sales')}
              creatingTemplate={creatingTemplate === 'sales'}
              exampleBlurb={ASSISTANT_TEMPLATES.sales.blurb}
            />
            <ProfileGroup
              title="DISCOVERY"
              profiles={discoveryProfiles}
              selectedId={selectedProfileId}
              onSelect={(id) => { setSelectedProfileId(id); setCvPreview(null); }}
              onCreate={() => handleCreateProfile('discovery')}
              canAccessCoach={canAccessCoach}
              gate={coachGate}
              onUpgrade={() => navigate('/pricing')}
              onUseExample={() => handleCreateFromTemplate('discovery')}
              creatingTemplate={creatingTemplate === 'discovery'}
              exampleBlurb={ASSISTANT_TEMPLATES.discovery.blurb}
            />
            <ProfileGroup
              title="CHAT ASSISTANT"
              profiles={voiceProfiles}
              selectedId={selectedProfileId}
              onSelect={(id) => { setSelectedProfileId(id); setCvPreview(null); }}
              onCreate={() => handleCreateProfile('voice')}
              canAccessCoach={canAccessCoach}
              gate={coachGate}
              onUpgrade={() => navigate('/pricing')}
              onUseExample={() => handleCreateFromTemplate('voice')}
              creatingTemplate={creatingTemplate === 'voice'}
              exampleBlurb={ASSISTANT_TEMPLATES.voice.blurb}
            />
          </aside>

          {/* ── Right column: editor ──────────────────────────── */}
          <main>
            {!selectedProfile ? (
              <EmptyState
                mode={searchParams.get('mode') === 'voice' ? 'voice' : 'interview'}
                onCreate={() => handleCreateProfile(searchParams.get('mode') === 'voice' ? 'voice' : 'interview')}
                onUpgrade={() => navigate('/pricing')}
                canAccessCoach={canAccessCoach}
                gate={coachGate}
              />
            ) : (
              <div className="space-y-5">
                {/* Profile name + active toggle */}
                <div className="p-5 rounded-2xl bg-surface-container-low border border-outline/20">
                  <label className="block">
                    <span className="text-[11px] font-bold text-on-surface-variant uppercase tracking-widest">
                      Profile name
                    </span>
                    <input
                      type="text"
                      value={profileDraft.name}
                      onChange={(e) =>
                        setProfileDraft((d) => ({ ...d, name: e.target.value }))
                      }
                      onBlur={handleSaveProfileMeta}
                      maxLength={PROFILE_NAME_MAX}
                      className="mt-1 w-full px-3 py-2 text-[14px] font-semibold bg-surface-container-highest border border-outline/20 rounded-lg text-on-surface focus:outline-none focus:ring-2 focus:ring-primary/20 focus:border-primary/50"
                    />
                  </label>

                  <label className="mt-4 flex items-center gap-3 cursor-pointer">
                    <input
                      type="checkbox"
                      className="sr-only peer"
                      checked={profileDraft.is_active}
                      onChange={(e) => {
                        setProfileDraft((d) => ({ ...d, is_active: e.target.checked }));
                      }}
                    />
                    <div className="relative w-11 h-6 bg-surface-container-highest peer-focus:outline-none peer-focus:ring-2 peer-focus:ring-primary/20 rounded-full peer peer-checked:bg-primary peer-checked:after:translate-x-full rtl:peer-checked:after:-translate-x-full after:content-[''] after:absolute after:top-[2px] after:start-[2px] after:bg-white after:border after:border-gray-300 after:rounded-full after:h-5 after:w-5 after:transition-all">
                      {profileDraft.is_active && (
                        <Star
                          size={10}
                          className="absolute top-[7px] start-[14px] text-white pointer-events-none"
                        />
                      )}
                    </div>
                    <div>
                      <span className="text-[13px] font-semibold text-on-surface">
                        Set as active {MODE_LABELS[selectedProfile.mode]} profile
                      </span>
                      <p className="text-[11px] text-on-surface-variant">
                        Only one {MODE_LABELS[selectedProfile.mode]} profile can be active at a time.
                      </p>
                    </div>
                  </label>

                  <div className="mt-4 flex justify-end gap-2">
                    <button
                      type="button"
                      onClick={handleDeleteProfile}
                      className="px-3 py-1.5 text-[12px] font-semibold text-red-500 hover:bg-red-500/10 border border-red-500/20 rounded-lg transition-colors"
                    >
                      <Trash2 size={12} className="inline mr-1" />
                      Delete Profile
                    </button>
                    <button
                      type="button"
                      onClick={handleSaveProfileMeta}
                      className="px-4 py-1.5 text-[12px] font-semibold bg-primary text-on-primary hover:brightness-105 rounded-lg transition-colors"
                    >
                      Save
                    </button>
                  </div>
                </div>

                {/* ── Pointer to the Website assistant ──────────────── */}
                {/* The widget itself lives on Integration, next to API keys and
                    webhooks — that is where people look for "put this on my
                    website". It used to be embedded here, and was undiscoverable:
                    you had to already know it existed to go looking in a profile
                    editor. This signpost is what remains. */}
                {isVoiceProfile && (
                  <button
                    type="button"
                    onClick={() => navigate('/developer')}
                    className="w-full p-4 rounded-2xl bg-primary/5 border border-primary/20 hover:bg-primary/10 transition-colors text-left flex items-center gap-3"
                  >
                    <Globe size={18} className="text-primary shrink-0" />
                    <div className="flex-1">
                      <p className="text-[13px] font-semibold text-on-surface">
                        Put this assistant on your website
                      </p>
                      <p className="text-[11px] text-on-surface-variant">
                        Visitors chat with it from your own site — set it up under Integration.
                      </p>
                    </div>
                    <ChevronRight size={16} className="text-on-surface-variant shrink-0" />
                  </button>
                )}

                {/* CV reference knowledge for interview and voice/chat. */}
                {(isInterviewProfile || isVoiceProfile) && !cvPreview && (
                  <div
                    className="p-5 rounded-2xl bg-surface-container-low border border-outline/20"
                    onDragOver={(e) => e.preventDefault()}
                    onDrop={handleDrop}
                  >
                    <h2 className="text-[11px] font-bold text-on-surface-variant uppercase tracking-widest mb-3 flex items-center gap-1.5">
                      <FileText size={13} />
                      Upload CV
                    </h2>
                    {isVoiceProfile && <button type="button" className="text-sm text-primary mb-3" onClick={() => navigate(`/chat-assistant?tab=knowledge&profile=${selectedProfileId}`)}>Add many project or workflow files in Knowledge Library</button>}
                    <p className="text-[12px] text-on-surface-variant mb-3">
                      Upload your CV and AI will extract your experience, skills, and achievements automatically.
                      You'll preview and choose what to keep.
                      {isVoiceProfile && ' Saved CV sections and Projects are used in chat. Only keep information you want this assistant to share with its users.'}
                    </p>
                    <button
                      type="button"
                      disabled={cvParsing || cvApplying || loadingKnowledge}
                      className="w-full border-2 border-dashed border-outline/30 hover:border-primary/50 rounded-xl p-6 text-center cursor-pointer transition-colors group disabled:opacity-60 disabled:cursor-wait"
                      onClick={() => fileInputRef.current?.click()}
                    >
                      {cvParsing ? (
                        <div className="flex flex-col items-center gap-2">
                          <Loader2 size={22} className="text-primary animate-spin" />
                          <p className="text-[12px] text-on-surface-variant">Extracting CV content…</p>
                        </div>
                      ) : (
                        <div className="flex flex-col items-center gap-2">
                          <Upload size={20} className="text-on-surface-variant group-hover:text-primary transition-colors" />
                          <p className="text-[13px] font-semibold text-on-surface group-hover:text-primary transition-colors">
                            Drop CV here or click to browse
                          </p>
                          <p className="text-[11px] text-on-surface-variant">.pdf or .docx · max 5 MB</p>
                        </div>
                      )}
                    </button>
                    <input
                      ref={fileInputRef}
                      type="file"
                      accept=".pdf,.docx"
                      disabled={cvParsing || cvApplying || loadingKnowledge}
                      className="hidden"
                      onChange={(e) => {
                        const f = e.target.files?.[0];
                        if (f) handleCvFile(f);
                      }}
                    />
                  </div>
                )}

                {/* ── CV Side-by-Side Preview ───────────────────────── */}
                {cvPreview && (
                  <div className="rounded-2xl bg-surface-container-low border border-primary/30 overflow-hidden">
                    {/* Preview header */}
                    <div className="flex items-center justify-between px-5 py-3 border-b border-outline/20 bg-primary/5">
                      <div className="flex items-center gap-2">
                        <FileText size={14} className="text-primary" />
                        <span className="text-[13px] font-bold text-on-surface">CV Preview — Choose what to apply</span>
                      </div>
                      <button
                        type="button"
                        onClick={() => setCvPreview(null)}
                        className="text-on-surface-variant hover:text-on-surface transition-colors p-1 rounded"
                        title="Dismiss preview"
                      >
                        <X size={14} />
                      </button>
                    </div>

                    <div className="p-5 space-y-4">
                      {/* Column headers */}
                      <div className="grid grid-cols-2 gap-4">
                        <p className="text-[10px] font-extrabold uppercase tracking-widest text-on-surface-variant">
                          Current Content
                        </p>
                        <p className="text-[10px] font-extrabold uppercase tracking-widest text-primary">
                          ✨ AI Extracted from CV
                        </p>
                      </div>

                      {/* Per-section rows */}
                      {CV_SECTIONS.map((section) => {
                        const extracted = cvPreview[section];
                        const existing = knowledge.find((k) => k.section === section);
                        const isChecked = cvChecked[section];
                        const hasExtracted = !!extracted;

                        return (
                          <div
                            key={section}
                            className={`rounded-xl border transition-colors ${
                              isChecked && hasExtracted
                                ? 'border-primary/30 bg-primary/3'
                                : 'border-outline/15 bg-surface-container-highest/30'
                            }`}
                          >
                            {/* Section header row */}
                            <div className="flex items-center justify-between px-3 py-2 border-b border-outline/10">
                              <span className="text-[12px] font-semibold text-on-surface">
                                {SECTION_LABELS[section]}
                              </span>
                              {hasExtracted ? (
                                <button
                                  type="button"
                                  onClick={() =>
                                    setCvChecked((prev) => ({ ...prev, [section]: !prev[section] }))
                                  }
                                  className={`flex items-center gap-1 text-[11px] font-semibold transition-colors px-2 py-0.5 rounded ${
                                    isChecked
                                      ? 'text-primary bg-primary/10'
                                      : 'text-on-surface-variant hover:text-on-surface'
                                  }`}
                                >
                                  {isChecked ? (
                                    <CheckSquare size={13} />
                                  ) : (
                                    <Square size={13} />
                                  )}
                                  {isChecked ? 'Will apply' : 'Skip'}
                                </button>
                              ) : (
                                <span className="text-[10px] text-on-surface-variant/60 italic">
                                  Nothing found
                                </span>
                              )}
                            </div>

                            {/* Side-by-side content */}
                            <div className="grid grid-cols-2 divide-x divide-outline/10">
                              {/* Left: current */}
                              <div className="px-3 py-2 min-h-[60px]">
                                {existing?.content ? (
                                  <p className="text-[11.5px] text-on-surface leading-relaxed whitespace-pre-wrap line-clamp-6">
                                    {existing.content}
                                  </p>
                                ) : (
                                  <p className="text-[11px] text-on-surface-variant/50 italic">Empty</p>
                                )}
                              </div>

                              {/* Right: extracted */}
                              <div className={`px-3 py-2 min-h-[60px] ${isChecked && hasExtracted ? 'bg-primary/5' : ''}`}>
                                {extracted ? (
                                  <p className="text-[11.5px] text-on-surface leading-relaxed whitespace-pre-wrap line-clamp-6">
                                    {extracted}
                                  </p>
                                ) : (
                                  <p className="text-[11px] text-on-surface-variant/50 italic">—</p>
                                )}
                              </div>
                            </div>
                          </div>
                        );
                      })}

                      {/* Action buttons */}
                      <div className="flex justify-end gap-2 pt-2">
                        <button
                          type="button"
                          onClick={() => setCvPreview(null)}
                          className="px-4 py-2 text-[12px] font-semibold text-on-surface-variant hover:bg-surface-container-high border border-outline/20 rounded-lg transition-colors"
                        >
                          Cancel
                        </button>
                        <button
                          type="button"
                          onClick={handleApplyCv}
                          disabled={cvApplying || CV_SECTIONS.every((s) => !cvChecked[s] || !cvPreview[s])}
                          className="flex items-center gap-1.5 px-4 py-2 text-[12px] font-semibold bg-primary text-on-primary hover:brightness-105 rounded-lg transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
                        >
                          {cvApplying ? (
                            <Loader2 size={13} className="animate-spin" />
                          ) : (
                            <CheckSquare size={13} />
                          )}
                          Apply Selected
                        </button>
                      </div>
                    </div>
                  </div>
                )}

                {/* Sections */}
                <div className="p-5 rounded-2xl bg-surface-container-low border border-outline/20">
                  <h2 className="text-[11px] font-bold text-on-surface-variant uppercase tracking-widest mb-3">
                    {isVoiceProfile ? 'Reference knowledge & instructions' : 'Sections'}
                  </h2>
                  {isVoiceProfile && !knowledge.some((k) => k.section === 'projects') && (
                    <button
                      type="button"
                      disabled={loadingKnowledge}
                      onClick={() => handleAddSection('projects')}
                      className="mb-3 px-3 py-2 text-[12px] font-semibold text-primary bg-primary/10 border border-primary/20 rounded-lg disabled:opacity-50"
                    >
                      <Plus size={12} className="inline mr-1" /> Add projects for reference
                    </button>
                  )}
                  {loadingKnowledge ? (
                    <p className="text-[12px] text-on-surface-variant py-4">Loading…</p>
                  ) : knowledge.length === 0 ? (
                    <p className="text-[12px] text-on-surface-variant py-4">
                      No sections yet. Add one below.
                    </p>
                  ) : (
                    <div className="space-y-3">
                      {knowledge.map((k) => (
                        <SectionEditor
                          key={k.id}
                          section={k}
                          startEditing={k.id === justAddedSectionId}
                          onSave={(content) => handleSectionSave(k.id, k.section, content)}
                          onCancel={(hadChanges) => {
                            if (hadChanges) showInfo('Changes discarded.');
                          }}
                          onDelete={() => handleDeleteSection(k.id)}
                        />
                      ))}
                    </div>
                  )}

                  {/* Add Section */}
                  {availableSectionsToAdd.length > 0 && (
                    <div className="mt-4 relative">
                      <button
                        type="button"
                        onClick={() => setShowAddSectionMenu((s) => !s)}
                        className="w-full px-3 py-2 text-[12px] font-semibold text-on-surface-variant border border-dashed border-outline/30 hover:border-primary/50 hover:text-primary rounded-lg transition-colors"
                      >
                        <Plus size={12} className="inline mr-1" />
                        Add Section
                      </button>
                      {showAddSectionMenu && (
                        <div className="absolute z-10 top-full left-0 right-0 mt-1 bg-surface border border-outline/20 rounded-lg shadow-lg overflow-hidden">
                          {availableSectionsToAdd.map((s) => (
                            <button
                              key={s}
                              type="button"
                              onClick={() => handleAddSection(s)}
                              className="w-full text-left px-3 py-2 text-[12px] hover:bg-surface-container-highest text-on-surface"
                            >
                              {SECTION_LABELS[s]}
                            </button>
                          ))}
                        </div>
                      )}
                    </div>
                  )}
                </div>
              </div>
            )}
          </main>
        </div>
      )}
    </div>
  );
}

// ── Sub-components ──────────────────────────────────────────────

type PlanGate = ReturnType<typeof planGate>;

function ProfileGroup({
  gate,
  title,
  profiles,
  selectedId,
  onSelect,
  onCreate,
  canAccessCoach,
  onUpgrade,
  onUseExample,
  creatingTemplate,
  exampleBlurb,
}: {
  gate: PlanGate;
  title: string;
  profiles: Profile[];
  selectedId: string | null;
  onSelect: (id: string) => void;
  onCreate: () => void;
  canAccessCoach: boolean;
  onUpgrade: () => void;
  onUseExample: () => void;
  creatingTemplate: boolean;
  exampleBlurb: string;
}) {
  return (
    <div>
      <p className="text-[10px] font-extrabold text-on-surface-variant uppercase tracking-widest mb-2 px-2">
        {title}
      </p>
      <div className="space-y-1">
        {profiles.length === 0 ? (
          <p className="text-[12px] text-on-surface-variant/70 px-2 py-1">
            No profiles yet
          </p>
        ) : (
          profiles.map((p) => (
            <button
              key={p.id}
              type="button"
              onClick={() => onSelect(p.id)}
              className={`w-full text-left px-3 py-2 rounded-lg text-[13px] flex items-center gap-2 transition-colors ${
                selectedId === p.id
                  ? 'bg-primary/10 text-primary font-semibold'
                  : 'text-on-surface hover:bg-surface-container-high'
              }`}
            >
              <ChevronRight
                size={12}
                className={`shrink-0 ${
                  selectedId === p.id ? 'opacity-100' : 'opacity-0'
                }`}
              />
              <span className="flex-1 truncate">{p.name}</span>
              {p.is_active && (
                <Star size={11} className="text-primary shrink-0" fill="currentColor" />
              )}
            </button>
          ))
        )}
        {/* One profile per mode: only offer "New" when this mode has none.
            For free (non-paid) users, show a locked CTA that links to /pricing
            instead of a button that would 403 on the backend. */}
        {profiles.length === 0 && (
          canAccessCoach ? (
            <>
              <button
                type="button"
                onClick={onCreate}
                className="w-full text-left px-3 py-1.5 rounded-lg text-[12px] text-on-surface-variant hover:text-primary hover:bg-surface-container-high transition-colors"
              >
                <Plus size={11} className="inline mr-1" /> New
              </button>
              {/* A blank knowledge base is why the assistant sounds generic —
                  offer something concrete to edit instead. */}
              <button
                type="button"
                onClick={onUseExample}
                disabled={creatingTemplate}
                className="w-full text-left px-3 py-1.5 rounded-lg text-[12px] text-on-surface-variant hover:text-primary hover:bg-surface-container-high transition-colors disabled:opacity-60 disabled:cursor-not-allowed"
                title={exampleBlurb}
              >
                {creatingTemplate ? (
                  <><Loader2 size={11} className="inline mr-1 animate-spin" /> Adding…</>
                ) : (
                  <><FileText size={11} className="inline mr-1" /> Use example</>
                )}
              </button>
            </>
          ) : (
            <button
              type="button"
              onClick={onUpgrade}
              className="w-full text-left px-3 py-1.5 rounded-lg text-[12px] text-on-surface-variant/70 hover:text-primary transition-colors flex items-center gap-1"
            >
              <Lock size={10} className="inline shrink-0" />
              <span className="truncate">{gate.badge}</span>
            </button>
          )
        )}
      </div>
    </div>
  );
}

/**
 * One knowledge section, read-only until you ask to edit it.
 *
 * This used to be a permanently-live textarea that saved 500ms after you
 * stopped typing. Two problems, both reported: with no border and a
 * transparent background it read as a display panel, so it wasn't obvious you
 * could type at all; and a silent autosave gives no answer to "did that
 * actually save?" — which matters most for the long, carefully-worded text
 * that lives here.
 *
 * `startEditing` opens a section immediately on creation, since a brand new
 * section is empty and there is nothing to read.
 */
function SectionEditor({
  section,
  onSave,
  onCancel,
  onDelete,
  startEditing = false,
}: {
  section: Knowledge;
  onSave: (content: string) => Promise<boolean>;
  onCancel: (hadUnsavedChanges: boolean) => void;
  onDelete: () => void;
  startEditing?: boolean;
}) {
  const [editing, setEditing] = useState(startEditing);
  const [local, setLocal] = useState(section.content);
  const [saving, setSaving] = useState(false);

  // Only resync from the server while NOT editing — otherwise a background
  // refresh would silently wipe what someone is part-way through typing.
  useEffect(() => {
    if (!editing) setLocal(section.content);
  }, [section.content, editing]);

  const dirty = local !== section.content;

  async function save() {
    setSaving(true);
    const ok = await onSave(local);
    setSaving(false);
    if (ok) setEditing(false);      // a failed save keeps their text on screen
  }

  function cancel() {
    // Only worth announcing when something was actually thrown away — a toast
    // on every stray Cancel is noise.
    onCancel(dirty);
    setLocal(section.content);
    setEditing(false);
  }

  return (
    <div className="border border-outline/15 rounded-lg overflow-hidden bg-surface-container-highest/50">
      <div className="flex items-center justify-between px-3 py-2 border-b border-outline/10">
        <span className="text-[12px] font-semibold text-on-surface">
          {SECTION_LABELS[section.section]}
        </span>
        <div className="flex items-center gap-1">
          {!editing && (
            <button
              type="button"
              onClick={() => setEditing(true)}
              className="inline-flex items-center gap-1 px-2 py-1 rounded-md text-[11px] font-semibold text-primary hover:bg-primary/10 transition-colors"
            >
              <Pencil size={11} /> Edit
            </button>
          )}
          <button
            type="button"
            onClick={onDelete}
            className="text-on-surface-variant hover:text-red-500 transition-colors p-1"
            title="Delete section"
          >
            <Trash2 size={12} />
          </button>
        </div>
      </div>

      {editing ? (
        <>
          {SECTION_HINTS[section.section] && (
            <p className="px-3 pt-2 text-[11px] leading-relaxed text-on-surface-variant">
              {SECTION_HINTS[section.section]}
            </p>
          )}
          <textarea
            value={local}
            autoFocus
            onChange={(e) => {
              const v = e.target.value;
              if (v.length > SECTION_CONTENT_MAX) return;
              setLocal(v);
            }}
            rows={10}
            maxLength={SECTION_CONTENT_MAX}
            placeholder={`Add ${SECTION_LABELS[section.section].toLowerCase()}…`}
            className="w-full px-3 py-2 text-[13px] bg-surface-container-lowest text-on-surface placeholder:text-on-surface-variant/60 focus:outline-none resize-y min-h-[160px]"
          />
          <div className="flex items-center justify-between gap-2 px-3 py-2 border-t border-outline/10 bg-surface-container-lowest/50">
            <span className="text-[10px] text-on-surface-variant/70">
              {local.length}/{SECTION_CONTENT_MAX}
            </span>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={cancel}
                disabled={saving}
                className="px-3 py-1.5 rounded-lg text-[12px] font-semibold text-on-surface-variant hover:text-on-surface disabled:opacity-40"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={save}
                disabled={saving || !dirty}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-[12px] font-semibold bg-primary text-on-primary hover:brightness-105 disabled:opacity-40 disabled:cursor-not-allowed"
              >
                {saving ? <Loader2 size={11} className="animate-spin" /> : <Check size={11} />}
                Save
              </button>
            </div>
          </div>
        </>
      ) : (
        <>
          {/* whitespace-pre-wrap so the paragraph breaks people wrote are the
              paragraph breaks they see. */}
          <div className="px-3 py-2 text-[13px] text-on-surface whitespace-pre-wrap break-words max-h-[220px] overflow-y-auto">
            {section.content || (
              <span className="text-on-surface-variant/60">
                Empty — click Edit to add {SECTION_LABELS[section.section].toLowerCase()}.
              </span>
            )}
          </div>
          <div className="px-3 py-1 text-[10px] text-on-surface-variant/70 border-t border-outline/10 bg-surface-container-lowest/50">
            {section.content.length}/{SECTION_CONTENT_MAX}
          </div>
        </>
      )}
    </div>
  );
}

function EmptyState({
  mode,
  onCreate,
  onUpgrade,
  canAccessCoach,
  gate,
}: {
  mode: 'voice' | 'interview';
  onCreate: () => void;
  onUpgrade: () => void;
  canAccessCoach: boolean;
  gate: PlanGate;
}) {
  return (
    <div className="p-12 rounded-2xl bg-surface-container-low border border-outline/20 text-center">
      <Brain size={36} className="mx-auto text-on-surface-variant mb-3" />
      <h2 className="text-[16px] font-semibold text-on-surface mb-1">
        No profile selected
      </h2>
      <p className="text-[13px] text-on-surface-variant mb-5">
        {canAccessCoach
          ? 'Create a profile to add your CV and reference knowledge for the assistant.'
          : `${gate.sentence} Upgrade to build interview, sales, and discovery profiles.`}
      </p>
      {canAccessCoach ? (
        <button
          type="button"
          onClick={onCreate}
          className="px-4 py-2 text-[13px] font-semibold bg-primary text-on-primary hover:brightness-105 rounded-lg transition-colors"
        >
          <Plus size={13} className="inline mr-1" /> Create {mode === 'voice' ? 'Chat Assistant' : 'Interview'} Profile
        </button>
      ) : (
        <button
          type="button"
          onClick={onUpgrade}
          className="px-4 py-2 text-[13px] font-semibold bg-primary text-on-primary hover:brightness-105 rounded-lg transition-colors inline-flex items-center gap-1.5"
        >
          <Lock size={13} />
          Upgrade
        </button>
      )}
    </div>
  );
}
