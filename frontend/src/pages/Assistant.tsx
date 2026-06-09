import { useState, useEffect, useCallback, useRef, useMemo } from 'react';
import { Brain, Plus, Trash2, Star, ChevronRight } from 'lucide-react';
import { useToast } from '../contexts/ToastContext';
import { assistantApi } from '../lib/assistant';
import type {
  Profile,
  Knowledge,
  KnowledgeSection,
} from '../types/assistant';
import { SECTION_LABELS, SECTIONS_BY_MODE } from '../types/assistant';

// ── Helpers ───────────────────────────────────────────────────────

// Debounce helper for the auto-save on textarea blur. We use a small
// module-level utility so the component code stays declarative.
function debounce<F extends (...args: any[]) => void>(fn: F, delay: number) {
  let t: ReturnType<typeof setTimeout> | null = null;
  return (...args: Parameters<F>) => {
    if (t) clearTimeout(t);
    t = setTimeout(() => fn(...args), delay);
  };
}

const PROFILE_NAME_MAX = 60;
const SECTION_CONTENT_MAX = 8000; // backend doesn't cap, but the UI does

// ── Main page ─────────────────────────────────────────────────────

export default function Assistant() {
  const { showError, showSuccess } = useToast();

  // Profile list (across both modes).
  const [profiles, setProfiles] = useState<Profile[]>([]);
  const [loadingProfiles, setLoadingProfiles] = useState(true);

  // Selected profile id (drives the right-column editor).
  const [selectedProfileId, setSelectedProfileId] = useState<string | null>(null);

  // Knowledge sections for the selected profile.
  const [knowledge, setKnowledge] = useState<Knowledge[]>([]);
  const [loadingKnowledge, setLoadingKnowledge] = useState(false);

  // Profile-edit state (name + active toggle). Kept in a separate
  // object so changes to one field don't re-render the whole tree.
  const [profileDraft, setProfileDraft] = useState<{ name: string; is_active: boolean }>({
    name: '',
    is_active: false,
  });

  // Add-section dropdown state.
  const [showAddSectionMenu, setShowAddSectionMenu] = useState(false);

  // Local mirror of in-progress edits to section textareas, keyed by
  // knowledge id. The debounced save below reads from this map. We
  // also seed it from the loaded knowledge rows in the useEffect.
  const sectionDrafts = useRef<Record<string, string>>({});

  // ── Load profiles on mount ────────────────────────────────────

  const loadProfiles = useCallback(async () => {
    setLoadingProfiles(true);
    try {
      const data = await assistantApi.listProfiles();
      setProfiles(data);
      // Auto-select the first interview or sales profile if nothing
      // is selected yet. Prioritize active ones.
      if (!selectedProfileId && data.length > 0) {
        const activeFirst = data.find((p) => p.is_active) || data[0];
        setSelectedProfileId(activeFirst.id);
      }
    } catch (e) {
      showError('Failed to load AI Assistant profiles.');
    } finally {
      setLoadingProfiles(false);
    }
  }, [selectedProfileId, showError]);

  useEffect(() => {
    loadProfiles();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // ── Load knowledge for selected profile ───────────────────────

  useEffect(() => {
    if (!selectedProfileId) {
      setKnowledge([]);
      return;
    }
    setLoadingKnowledge(true);
    assistantApi
      .listKnowledge(selectedProfileId)
      .then((rows) => {
        setKnowledge(rows);
        // Seed drafts for any rows the user might edit.
        rows.forEach((r) => {
          sectionDrafts.current[r.id] = r.content;
        });
      })
      .catch(() => {
        showError('Failed to load knowledge sections.');
        setKnowledge([]);
      })
      .finally(() => setLoadingKnowledge(false));
  }, [selectedProfileId, showError]);

  // Sync the profile-draft state when the selected profile changes.
  useEffect(() => {
    const p = profiles.find((x) => x.id === selectedProfileId);
    if (p) {
      setProfileDraft({ name: p.name, is_active: p.is_active });
    }
  }, [selectedProfileId, profiles]);

  // ── Profile CRUD ──────────────────────────────────────────────

  const handleCreateProfile = async (mode: 'interview' | 'sales') => {
    const name = window.prompt(
      `Name your new ${mode} profile:`,
      mode === 'interview' ? 'My Interview Profile' : 'My Sales Profile'
    );
    if (!name || !name.trim()) return;
    try {
      const created = await assistantApi.createProfile({ mode, name: name.trim() });
      setProfiles((prev) => [...prev, created]);
      setSelectedProfileId(created.id);
      showSuccess(`${mode === 'interview' ? 'Interview' : 'Sales'} profile created.`);
    } catch (e) {
      showError('Failed to create profile.');
    }
  };

  const handleSaveProfileMeta = async () => {
    if (!selectedProfileId) return;
    const trimmed = profileDraft.name.trim();
    if (!trimmed) {
      showError('Profile name cannot be empty.');
      return;
    }
    if (trimmed.length > PROFILE_NAME_MAX) {
      showError(`Profile name is too long (max ${PROFILE_NAME_MAX} chars).`);
      return;
    }
    const current = profiles.find((p) => p.id === selectedProfileId);
    if (!current) return;

    const nameChanged = trimmed !== current.name;
    const activeChanged = profileDraft.is_active !== current.is_active;
    if (!nameChanged && !activeChanged) return;

    try {
      const updated = await assistantApi.updateProfile(selectedProfileId, {
        name: nameChanged ? trimmed : undefined,
        is_active: activeChanged ? profileDraft.is_active : undefined,
      });
      // If we just activated this profile, the backend will have
      // deactivated the previous active one. Refresh the full list
      // to pick up that cascade in the sidebar UI.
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
    if (
      !window.confirm(
        `Delete "${current.name}"? This removes all of its knowledge sections.`
      )
    )
      return;
    try {
      await assistantApi.deleteProfile(selectedProfileId);
      setProfiles((prev) => prev.filter((p) => p.id !== selectedProfileId));
      setSelectedProfileId(null);
      setKnowledge([]);
      showSuccess('Profile deleted.');
    } catch (e) {
      showError('Failed to delete profile.');
    }
  };

  // ── Section CRUD ──────────────────────────────────────────────

  const saveSectionContent = useCallback(
    async (knowledgeId: string, content: string) => {
      try {
        await assistantApi.updateKnowledge(knowledgeId, { content });
        setKnowledge((prev) =>
          prev.map((k) => (k.id === knowledgeId ? { ...k, content } : k))
        );
      } catch {
        showError('Failed to save section.');
      }
    },
    [showError]
  );

  // Debounced auto-save (500ms) — fires after the user pauses typing.
  const debouncedSave = useMemo(
    () => debounce((id: string, content: string) => saveSectionContent(id, content), 500),
    [saveSectionContent]
  );

  const handleSectionContentChange = (knowledgeId: string, content: string) => {
    sectionDrafts.current[knowledgeId] = content;
    debouncedSave(knowledgeId, content);
  };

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

  // ── Derived UI state ──────────────────────────────────────────

  const selectedProfile = profiles.find((p) => p.id === selectedProfileId) || null;
  const availableSectionsToAdd: KnowledgeSection[] = useMemo(() => {
    if (!selectedProfile) return [];
    const used = new Set(knowledge.map((k) => k.section));
    return SECTIONS_BY_MODE[selectedProfile.mode].filter((s) => !used.has(s));
  }, [selectedProfile, knowledge]);

  // Group profiles by mode for the sidebar.
  const interviewProfiles = profiles.filter((p) => p.mode === 'interview');
  const salesProfiles = profiles.filter((p) => p.mode === 'sales');

  // ── Render ────────────────────────────────────────────────────

  return (
    <div className="max-w-6xl mx-auto px-4 py-8">
      {/* Header */}
      <div className="flex items-center justify-between mb-6">
        <div className="flex items-center gap-2">
          <Brain size={22} className="text-primary" />
          <h1 className="text-[22px] font-bold text-on-surface">AI Assistant</h1>
        </div>
        <p className="text-[12px] text-on-surface-variant hidden md:block">
          Knowledge base profiles for real-time sales & interview coaching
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
              onSelect={setSelectedProfileId}
              onCreate={() => handleCreateProfile('interview')}
            />
            <ProfileGroup
              title="SALES"
              profiles={salesProfiles}
              selectedId={selectedProfileId}
              onSelect={setSelectedProfileId}
              onCreate={() => handleCreateProfile('sales')}
            />
          </aside>

          {/* ── Right column: editor ──────────────────────────── */}
          <main>
            {!selectedProfile ? (
              <EmptyState onCreate={() => handleCreateProfile('interview')} />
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
                        Set as active {selectedProfile.mode} profile
                      </span>
                      <p className="text-[11px] text-on-surface-variant">
                        Only one {selectedProfile.mode} profile can be active at a time.
                      </p>
                    </div>
                  </label>

                  {/* Save profile meta button (explicit, in addition to onBlur) */}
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

                {/* Sections */}
                <div className="p-5 rounded-2xl bg-surface-container-low border border-outline/20">
                  <h2 className="text-[11px] font-bold text-on-surface-variant uppercase tracking-widest mb-3">
                    Sections
                  </h2>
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
                          onChange={(content) => handleSectionContentChange(k.id, content)}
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

function ProfileGroup({
  title,
  profiles,
  selectedId,
  onSelect,
  onCreate,
}: {
  title: string;
  profiles: Profile[];
  selectedId: string | null;
  onSelect: (id: string) => void;
  onCreate: () => void;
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
        <button
          type="button"
          onClick={onCreate}
          className="w-full text-left px-3 py-1.5 rounded-lg text-[12px] text-on-surface-variant hover:text-primary hover:bg-surface-container-high transition-colors"
        >
          <Plus size={11} className="inline mr-1" /> New
        </button>
      </div>
    </div>
  );
}

function SectionEditor({
  section,
  onChange,
  onDelete,
}: {
  section: Knowledge;
  onChange: (content: string) => void;
  onDelete: () => void;
}) {
  // Local state mirror so typing is responsive; the parent handles
  // debounced save.
  const [local, setLocal] = useState(section.content);

  // If the section prop changes (e.g. after a re-fetch), resync local.
  useEffect(() => {
    setLocal(section.content);
  }, [section.content]);

  return (
    <div className="border border-outline/15 rounded-lg overflow-hidden bg-surface-container-highest/50">
      <div className="flex items-center justify-between px-3 py-2 border-b border-outline/10">
        <span className="text-[12px] font-semibold text-on-surface">
          {SECTION_LABELS[section.section]}
        </span>
        <button
          type="button"
          onClick={onDelete}
          className="text-on-surface-variant hover:text-red-500 transition-colors p-1"
          title="Delete section"
        >
          <Trash2 size={12} />
        </button>
      </div>
      <textarea
        value={local}
        onChange={(e) => {
          const v = e.target.value;
          if (v.length > SECTION_CONTENT_MAX) return;
          setLocal(v);
          onChange(v);
        }}
        rows={5}
        maxLength={SECTION_CONTENT_MAX}
        placeholder={`Add ${SECTION_LABELS[section.section].toLowerCase()}…`}
        className="w-full px-3 py-2 text-[13px] bg-transparent text-on-surface placeholder:text-on-surface-variant/60 focus:outline-none resize-y min-h-[80px]"
      />
      <div className="px-3 py-1 text-[10px] text-on-surface-variant/70 border-t border-outline/10 bg-surface-container-lowest/50">
        {local.length}/{SECTION_CONTENT_MAX} • auto-saves 500ms after you stop typing
      </div>
    </div>
  );
}

function EmptyState({ onCreate }: { onCreate: () => void }) {
  return (
    <div className="p-12 rounded-2xl bg-surface-container-low border border-outline/20 text-center">
      <Brain size={36} className="mx-auto text-on-surface-variant mb-3" />
      <h2 className="text-[16px] font-semibold text-on-surface mb-1">
        No profile selected
      </h2>
      <p className="text-[13px] text-on-surface-variant mb-5">
        Create a profile to start building a knowledge base for the AI coach.
      </p>
      <button
        type="button"
        onClick={onCreate}
        className="px-4 py-2 text-[13px] font-semibold bg-primary text-on-primary hover:brightness-105 rounded-lg transition-colors"
      >
        <Plus size={13} className="inline mr-1" /> Create Interview Profile
      </button>
    </div>
  );
}
