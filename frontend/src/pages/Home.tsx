import { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { Check, AlignLeft, Clock, User, X, Radio, Languages, Bot, MessagesSquare } from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';
import { ProcessingFeature } from '../components';

const mockData = {
  'Podcast': {
    filename: 'business-podcast-ep12.mp3',
    transcript: [
      "If you've ever wanted to start a software business and if you thought vibe coding made it easy, it just got a whole lot easier. Because for the last 20 years, if you wanted to build real wealth in tech, there was one thing that everyone chased — SaaS, software as a service.",
      "You build something once and people pay you every single month to use it. It's recurring revenue and it scales infinitely if you do it right."
    ],
    results: [
      {
        title: "Executive summary",
        items: [
          "SaaS generates recurring, scalable revenue",
          "Companies sell for 10-50x annual revenue",
          "Vibe coding has dramatically lowered the barrier"
        ]
      },
      {
        title: "Speaker labels",
        badge: "+ on demand",
        isChecklist: false,
        items: [
          { label: "Host:", text: '"You build something once..."' },
          { label: "Guest:", text: '"That\'s why I switched to SaaS..."' }
        ]
      }
    ]
  },
  'Team meeting': {
    filename: 'team-standup-apr22.mp4',
    transcript: [
      "Alright let's get started. Quick updates from everyone — keep it short. We've got the product demo at two so we need to be out of here by nine thirty.",
      "Engineering, what's the status on the auth fix? We had three support tickets come in overnight and the client is watching closely on this one.",
      "Yeah so we identified the root cause last night. It's a token expiry edge case. Fix is ready, just needs a code review before we push to staging."
    ],
    results: [
      {
        title: "Executive summary",
        items: [
          "Auth fix identified — token expiry edge case",
          "Awaiting code review before staging push",
          "Product demo at 2pm — standup kept short"
        ]
      },
      {
        title: "Action items",
        isChecklist: true,
        items: [
          "Review auth fix PR before noon",
          "Prepare for 2pm product demo",
          "Close 3 overnight support tickets"
        ]
      }
    ]
  },
  'Lecture': {
    filename: 'intro-to-ml-lecture3.mp3',
    transcript: [
      "So last week we covered supervised learning and the basic intuition behind gradient descent. Today we're going to go deeper into how neural networks actually learn — specifically backpropagation.",
      "The key idea is this: we want to know how much each weight in the network contributed to the final error. And we do that by working backwards from the output layer, applying the chain rule at each step."
    ],
    results: [
      {
        title: "Executive summary",
        items: [
          "Lecture covers backpropagation in neural networks",
          "Chain rule used to attribute error to each weight",
          "Builds on supervised learning & gradient descent"
        ]
      },
      {
        title: "Key concepts",
        isChecklist: true,
        items: [
          "Backpropagation",
          "Chain rule",
          "Weight error attribution"
        ]
      }
    ]
  },
  'Voice memo': {
    filename: 'idea-dump-tuesday.m4a',
    transcript: [
      "Okay so I just had a thought — what if we reframe the onboarding flow entirely. Instead of asking users to set up their profile first, we let them experience the core feature immediately. Like, drop them straight into a sample transcript.",
      "The hypothesis is that if they see the value in the first thirty seconds, activation rate goes up. We should probably A/B test this against the current flow."
    ],
    results: [
      {
        title: "Executive summary",
        items: [
          "Idea: skip profile setup, show core value first",
          "Show sample transcript on first load",
          "Hypothesis: faster activation improves retention"
        ]
      },
      {
        title: "Action items",
        isChecklist: true,
        items: [
          "Design new onboarding flow",
          "Set up A/B test vs current flow"
        ]
      }
    ]
  },
  'Interview': {
    filename: 'founder-interview-sara.mp3',
    transcript: [
      "So tell me about the moment you decided to go full-time on the startup. What was the tipping point?",
      "Honestly it was when we hit a thousand users without any marketing. I was still at my day job, responding to support emails at midnight, and I realised — if this is growing on its own, I need to give it my full attention or I'll always wonder what could have been."
    ],
    results: [
      {
        title: "Executive summary",
        items: [
          "Founder went full-time after hitting 1,000 users organically",
          "Was managing support while still employed",
          "Organic growth was the deciding signal"
        ]
      },
      {
        title: "Speaker labels",
        badge: "+ on demand",
        isChecklist: false,
        items: [
          { label: "Interviewer:", text: '"What was the tipping point?"' },
          { label: "Sara:", text: '"When we hit a thousand users..."' }
        ]
      }
    ]
  },
  'Live Transcript': {
    filename: 'live-session-recording',
    transcript: [
      "Good morning everyone, welcome to today's product review session. We'll be going through the Q2 roadmap and I want to get everyone's thoughts on the prioritization.",
      "So the first item on the agenda is the new onboarding flow. Design has put together three concepts and we need to align on which direction to take before the end of this week."
    ],
    results: [
      {
        title: "Live summary",
        items: [
          "Q2 roadmap review in progress",
          "Onboarding flow — 3 concepts under review",
          "Decision needed by end of week"
        ]
      },
      {
        title: "Real-time speaker labels",
        badge: "live",
        isChecklist: false,
        items: [
          { label: "Host:", text: '"Welcome to today\'s product review..."' },
          { label: "Designer:", text: '"Three concepts ready for review..."' }
        ]
      }
    ]
  },
  'Live Translator': {
    filename: 'live-translator — Tagalog → English',
    transcript: [
      "Magandang umaga sa inyong lahat. Simulan natin ang pulong — gusto kong marinig muna ang update tungkol sa bagong produkto.",
      "Sa ngayon, natapos na namin ang unang bersyon at handa na itong subukan ng mga customer sa susunod na linggo."
    ],
    results: [
      {
        title: "Instant translation",
        badge: "live",
        isChecklist: false,
        items: [
          { label: "EN:", text: '"Good morning everyone. Let\'s start the meeting — I want to hear the product update first."' },
          { label: "EN:", text: '"We\'ve finished the first version and it\'s ready for customer testing next week."' }
        ]
      },
      {
        title: "How it works",
        isChecklist: true,
        items: [
          "Speak in ~99 languages — English out in real time",
          "Each sentence translated as it's spoken",
          "Full bilingual transcript saved to your account"
        ]
      }
    ]
  },
  'Voice AI': {
    filename: 'voice-agent — "Aria" (your configurable persona)',
    transcript: [
      "You: Hi Aria, I have a discovery call with a logistics company in ten minutes. What should I lead with?",
      "You: They mentioned last time that their dispatch team is drowning in phone calls."
    ],
    results: [
      {
        title: "Aria replies — out loud",
        badge: "spoken",
        isChecklist: false,
        items: [
          { label: "Aria:", text: '"Open with the dispatch pain. Ask how many calls a day they handle and what one missed call costs them."' },
          { label: "Aria:", text: '"Then anchor your demo on call volume — that\'s the number they already feel."' }
        ]
      },
      {
        title: "You define the agent",
        isChecklist: true,
        items: [
          "Set its role, greeting & guardrails",
          "Feed it your own knowledge",
          "Talk naturally — it listens, thinks & speaks back"
        ]
      }
    ]
  },
  'API & Webhooks': {
    filename: 'POST /api/v1/transcribe/url',
    transcript: [
      `curl -X POST https://soundinked.com/api/v1/transcribe/url \\`,
      `  -H "X-API-Key: sk_live_YOUR_KEY" \\`,
      `  -H "Content-Type: application/json" \\`,
      `  -d '{"url": "https://youtube.com/watch?v=abc123"}'`,
    ],
    results: [
      {
        title: "Webhook delivered",
        items: [
          'event: "transcription.completed"',
          'task_id: "abc-123-xyz"',
          'transcript: "Full text here..."',
          'duration_seconds: 212'
        ]
      },
      {
        title: "Status polling",
        isChecklist: true,
        items: [
          "Submit URL → get task_id instantly",
          "Poll GET /api/v1/status/{task_id}",
          "Webhook fires on completion"
        ]
      }
    ]
  }
};

type TabType = keyof typeof mockData;
const tabs: TabType[] = ['Podcast', 'Team meeting', 'Lecture', 'Voice memo', 'Interview', 'Live Transcript', 'Live Translator', 'Voice AI', 'API & Webhooks'];

export default function Home() {
  const { user } = useAuth();
  const [activeTab, setActiveTab] = useState<TabType>('Podcast');
  const [isAutoPlaying, setIsAutoPlaying] = useState(true);
  const [animState, setAnimState] = useState<'entered' | 'exiting' | 'entering'>('entered');
  const navigate = useNavigate();

  const currentMockData = mockData[activeTab];

  const changeTab = (tab: TabType) => {
    if (tab === activeTab) return;
    setAnimState('exiting');
    setTimeout(() => {
      setActiveTab(tab);
      setAnimState('entering');
      setTimeout(() => {
        setAnimState('entered');
      }, 50);
    }, 200);
  };

  const getAnimClasses = () => {
    if (animState === 'exiting') return 'opacity-0 -translate-x-4 transition-all duration-200 ease-out';
    if (animState === 'entering') return 'opacity-0 translate-x-4 transition-none';
    return 'opacity-100 translate-x-0 transition-all duration-300 ease-out';
  };

  useEffect(() => {
    if (!isAutoPlaying) return;
    
    const timer = setTimeout(() => {
      const currentIndex = tabs.indexOf(activeTab);
      const nextIndex = (currentIndex + 1) % tabs.length;
      changeTab(tabs[nextIndex]);
    }, 5000); // 5 seconds
    
    return () => clearTimeout(timer);
  }, [activeTab, isAutoPlaying]);

  const handleTabClick = (tab: TabType) => {
    setIsAutoPlaying(false);
    changeTab(tab);
  };


  return (
    <div className="w-full flex flex-col items-center">
      <div className="w-full max-w-[1200px] mx-auto px-6 pt-6 pb-12 lg:py-12 flex flex-col items-center">



      <ProcessingFeature />

      {/* What You Get Section */}
      <section className="w-full max-w-4xl py-10 flex flex-col items-center">
        <div className="w-full text-left mb-4">
          <p className="text-[10px] font-bold text-on-surface-variant uppercase tracking-widest">What you get</p>
        </div>
        
        {/* Tabs */}
        <div className="flex flex-wrap gap-2 w-full mb-6">
          {tabs.map((tab) => (
            <button
              key={tab}
              onClick={() => handleTabClick(tab)}
              className={`px-4 py-1.5 text-sm rounded-full border transition-all ${
                activeTab === tab
                  ? 'bg-primary border-primary text-on-primary shadow-glow font-semibold'
                  : 'bg-transparent border-outline/30 text-on-surface-variant hover:border-outline/60'
              }`}
            >
              {tab}
            </button>
          ))}
        </div>

        {/* Mock UI Box */}
        <div className="w-full bg-surface-container-low border border-outline/30 rounded-2xl overflow-hidden shadow-ambient text-left h-[700px] sm:h-[550px] md:h-[450px] flex flex-col">
          <div className={`flex-1 flex flex-col ${getAnimClasses()}`}>
            {/* Top Bar */}
            <div className="flex items-center px-5 py-3 border-b border-outline/30 bg-surface-container/50">
              <span className="text-sm font-semibold text-on-surface">{currentMockData.filename}</span>
            </div>

            {/* Columns */}
            <div className="flex flex-col md:flex-row flex-1 overflow-y-auto">
              {/* Left Col: Raw Transcript */}
              <div className="flex-1 p-6 border-b md:border-b-0 md:border-r border-outline/30">
                <p className="text-[10px] font-bold text-on-surface-variant uppercase tracking-widest mb-4">
                  {activeTab === 'Live Translator' ? 'Live speech — original language'
                    : activeTab === 'Voice AI' ? 'You speak'
                    : activeTab === 'API & Webhooks' ? 'Your request'
                    : 'Raw Transcript'}
                </p>
                <div className="space-y-4">
                  {currentMockData.transcript.map((para, i) => (
                    <p key={i} className="text-sm text-on-surface-variant leading-relaxed">{para}</p>
                  ))}
                </div>
              </div>

              {/* Right Col: AI Results */}
              <div className="flex-1 p-6 bg-surface-container/20">
                <p className="text-[10px] font-bold text-on-surface-variant uppercase tracking-widest mb-4">SoundInked AI Results</p>
                <div className="space-y-4">
                  {currentMockData.results.map((result, i) => (
                    <div key={i} className="bg-surface-container border border-outline/20 rounded-xl p-4 transition-all duration-300 hover:-translate-y-1 hover:shadow-md hover:border-primary/30">
                      <div className="flex items-center gap-2 mb-3">
                        {result.badge && (
                          <span className="px-2 py-0.5 text-[10px] font-bold text-primary bg-primary-fixed rounded-full uppercase tracking-wider">
                            {result.badge}
                          </span>
                        )}
                        <h4 className="text-sm font-bold text-on-surface">{result.title}</h4>
                      </div>
                      
                      <div className="space-y-2">
                        {result.items.map((item: any, j) => {
                          if (typeof item === 'string') {
                            return (
                              <div key={j} className="flex gap-2 text-sm text-on-surface-variant">
                                <span className={result.isChecklist ? "text-primary" : "text-outline"}>
                                  {result.isChecklist ? <Check size={14} className="mt-0.5" /> : "-"}
                                </span>
                                <span className="leading-relaxed">{item}</span>
                              </div>
                            );
                          } else {
                            return (
                              <div key={j} className="flex gap-2 text-sm text-on-surface-variant">
                                <span className="text-primary"><Check size={14} className="mt-0.5" /></span>
                                <span className="font-semibold text-on-surface min-w-max">{item.label}</span>
                                <span className="leading-relaxed text-on-surface-variant">{item.text}</span>
                              </div>
                            );
                          }
                        })}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* WHY SOUNDINKED Comparison Section */}
      </div>

      <section className="w-full bg-[#f5f3ff] py-24 px-6 flex flex-col items-center">
        <div className="w-full max-w-4xl">
          <p className="text-[10px] font-bold text-[#818cf8] uppercase tracking-widest text-center mb-4">
            Why SoundInked
          </p>
          <h2 className="text-3xl sm:text-4xl font-extrabold text-[#111827] font-display text-center mb-3 tracking-tight">
            Not just transcription. Structured intelligence.
          </h2>
          <p className="text-[15px] text-[#4b5563] text-center mb-12">
            Most tools stop at a wall of text. SoundInked turns audio into decisions.
          </p>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-6 items-stretch">
            {/* Other tools */}
            <div className="bg-white rounded-2xl p-8 flex flex-col border border-[#fecdd3] shadow-sm">
              <div className="inline-block self-start mb-8">
                <span className="text-[13px] font-bold text-[#b91c1c] bg-[#fee2e2] px-4 py-2 rounded-full">
                  Other transcription tools
                </span>
              </div>
              <ul className="space-y-5">
                <li className="flex gap-3 text-[15px] text-[#4b5563]">
                  <X size={18} className="text-[#f43f5e] shrink-0 mt-0.5" strokeWidth={2.5} />
                  <span>Raw text dump — you do all the work</span>
                </li>
                <li className="flex gap-3 text-[15px] text-[#4b5563]">
                  <X size={18} className="text-[#f43f5e] shrink-0 mt-0.5" strokeWidth={2.5} />
                  <span>No speaker detection out of the box</span>
                </li>
                <li className="flex gap-3 text-[15px] text-[#4b5563]">
                  <X size={18} className="text-[#f43f5e] shrink-0 mt-0.5" strokeWidth={2.5} />
                  <span>Copy-paste into another AI tool for summaries</span>
                </li>
                <li className="flex gap-3 text-[15px] text-[#4b5563]">
                  <X size={18} className="text-[#f43f5e] shrink-0 mt-0.5" strokeWidth={2.5} />
                  <span>Transcribe only — no translation, no voice</span>
                </li>
                <li className="flex gap-3 text-[15px] text-[#4b5563]">
                  <X size={18} className="text-[#f43f5e] shrink-0 mt-0.5" strokeWidth={2.5} />
                  <span>Expensive per-minute pricing</span>
                </li>
                <li className="flex gap-3 text-[15px] text-[#4b5563]">
                  <X size={18} className="text-[#f43f5e] shrink-0 mt-0.5" strokeWidth={2.5} />
                  <span>Cloud-only, privacy concerns</span>
                </li>
              </ul>
            </div>

            {/* SoundInked */}
            <div className="bg-white rounded-2xl p-8 flex flex-col border border-[#a7f3d0] shadow-sm">
              <div className="inline-block self-start mb-8">
                <span className="text-[13px] font-bold text-[#047857] bg-[#d1fae5] px-4 py-2 rounded-full">
                  SoundInked
                </span>
              </div>
              <ul className="space-y-5">
                <li className="flex gap-3 text-[15px] text-[#4b5563]">
                  <Check size={18} className="text-[#10b981] shrink-0 mt-0.5" strokeWidth={3} />
                  <span>Transcript + summary + action items in one click</span>
                </li>
                <li className="flex gap-3 text-[15px] text-[#4b5563]">
                  <Check size={18} className="text-[#10b981] shrink-0 mt-0.5" strokeWidth={3} />
                  <span>Automatic speaker detection and labeling</span>
                </li>
                <li className="flex gap-3 text-[15px] text-[#4b5563]">
                  <Check size={18} className="text-[#10b981] shrink-0 mt-0.5" strokeWidth={3} />
                  <span>AI analysis built-in — no extra tools needed</span>
                </li>
                <li className="flex gap-3 text-[15px] text-[#4b5563]">
                  <Check size={18} className="text-[#10b981] shrink-0 mt-0.5" strokeWidth={3} />
                  <span>Live translation & a talking AI agent, same credits</span>
                </li>
                <li className="flex gap-3 text-[15px] text-[#4b5563]">
                  <Check size={18} className="text-[#10b981] shrink-0 mt-0.5" strokeWidth={3} />
                  <span>Credit-based — pay only for what you use</span>
                </li>
                <li className="flex gap-3 text-[15px] text-[#4b5563]">
                  <Check size={18} className="text-[#10b981] shrink-0 mt-0.5" strokeWidth={3} />
                  <span>Encrypted, purged after export</span>
                </li>
              </ul>
            </div>
          </div>
        </div>
      </section>

      <div className="w-full max-w-[1200px] mx-auto px-6 flex flex-col items-center">

      {/* Testimonials Section */}
      <section className="w-full max-w-5xl py-20 text-center">
        <p className="text-[10px] font-bold text-[#818cf8] uppercase tracking-widest mb-4">
          Real results
        </p>
        <h2 className="text-3xl sm:text-4xl font-extrabold text-[#111827] font-display mb-3 tracking-tight">
          People who stopped re-listening
        </h2>
        <p className="text-[15px] text-[#4b5563] mb-12">
          From solo researchers to startup teams — here's what they say.
        </p>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-6 text-left relative">
          {/* Subtle background glow for the whole section */}
          <div className="absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 w-3/4 h-3/4 bg-primary/5 rounded-full blur-[100px] pointer-events-none -z-10"></div>

          {/* Card 1 */}
          <div className="relative group bg-surface/60 backdrop-blur-xl border border-outline/30 rounded-3xl p-8 flex flex-col gap-6 shadow-ambient transition-all duration-500 hover:-translate-y-2 hover:shadow-2xl hover:border-primary/50 overflow-hidden">
            <div className="absolute inset-0 bg-gradient-to-br from-primary/5 to-transparent opacity-0 group-hover:opacity-100 transition-opacity duration-500 pointer-events-none"></div>
            <div className="flex gap-1 text-primary text-sm relative z-10">
              ★★★★★
            </div>
            <p className="text-[15px] text-on-surface-variant leading-relaxed italic font-medium flex-1 relative z-10">
              "I record every client call. SoundInked turns them into CRM notes in under a minute. I've saved at least 5 hours a week since switching."
            </p>
            <div className="flex items-center gap-4 relative z-10">
              <div className="w-11 h-11 rounded-full bg-gradient-to-br from-primary to-primary-fixed text-on-primary flex items-center justify-center font-extrabold text-sm shadow-md">
                JK
              </div>
              <div className="flex flex-col">
                <span className="text-[14px] font-bold text-on-surface">Jordan Kim</span>
                <span className="text-[12px] text-on-surface-variant">Sales Lead, Vercel</span>
              </div>
            </div>
            <div className="mt-2 relative z-10">
              <span className="inline-block text-[11px] font-bold text-primary bg-primary/10 border border-primary/20 px-3 py-1.5 rounded-full shadow-sm">
                Saves 5 hrs/week
              </span>
            </div>
          </div>

          {/* Card 2 */}
          <div className="relative group bg-surface/60 backdrop-blur-xl border border-outline/30 rounded-3xl p-8 flex flex-col gap-6 shadow-ambient transition-all duration-500 hover:-translate-y-2 hover:shadow-2xl hover:border-primary/50 overflow-hidden">
            <div className="absolute inset-0 bg-gradient-to-br from-primary/5 to-transparent opacity-0 group-hover:opacity-100 transition-opacity duration-500 pointer-events-none"></div>
            <div className="flex gap-1 text-primary text-sm relative z-10">
              ★★★★★
            </div>
            <p className="text-[15px] text-on-surface-variant leading-relaxed italic font-medium flex-1 relative z-10">
              "We process 30+ podcast episodes a month. The speaker labels alone are worth the price — I used to spend hours on that manually."
            </p>
            <div className="flex items-center gap-4 relative z-10">
              <div className="w-11 h-11 rounded-full bg-gradient-to-br from-[#0ea5e9] to-[#38bdf8] text-white flex items-center justify-center font-extrabold text-sm shadow-md">
                MR
              </div>
              <div className="flex flex-col">
                <span className="text-[14px] font-bold text-on-surface">Maya Reyes</span>
                <span className="text-[12px] text-on-surface-variant">Podcast Producer</span>
              </div>
            </div>
            <div className="mt-2 relative z-10">
              <span className="inline-block text-[11px] font-bold text-[#0ea5e9] bg-[#0ea5e9]/10 border border-[#0ea5e9]/20 px-3 py-1.5 rounded-full shadow-sm">
                30+ eps/month processed
              </span>
            </div>
          </div>

          {/* Card 3 */}
          <div className="relative group bg-surface/60 backdrop-blur-xl border border-outline/30 rounded-3xl p-8 flex flex-col gap-6 shadow-ambient transition-all duration-500 hover:-translate-y-2 hover:shadow-2xl hover:border-primary/50 overflow-hidden">
            <div className="absolute inset-0 bg-gradient-to-br from-primary/5 to-transparent opacity-0 group-hover:opacity-100 transition-opacity duration-500 pointer-events-none"></div>
            <div className="flex gap-1 text-primary text-sm relative z-10">
              ★★★★★
            </div>
            <p className="text-[15px] text-on-surface-variant leading-relaxed italic font-medium flex-1 relative z-10">
              "My PhD interviews used to take days to transcribe and code. SoundInked does it in minutes with accuracy better than anything I've tried."
            </p>
            <div className="flex items-center gap-4 relative z-10">
              <div className="w-11 h-11 rounded-full bg-gradient-to-br from-[#8b5cf6] to-[#a78bfa] text-white flex items-center justify-center font-extrabold text-sm shadow-md">
                AT
              </div>
              <div className="flex flex-col">
                <span className="text-[14px] font-bold text-on-surface">Alex Torres</span>
                <span className="text-[12px] text-on-surface-variant">PhD Researcher, UCL</span>
              </div>
            </div>
            <div className="mt-2 relative z-10">
              <span className="inline-block text-[11px] font-bold text-[#8b5cf6] bg-[#8b5cf6]/10 border border-[#8b5cf6]/20 px-3 py-1.5 rounded-full shadow-sm">
                Days &rarr; minutes
              </span>
            </div>
          </div>
        </div>
      </section>

      </div>
      
      {/* Full width Features Section */}
      <section className="w-full bg-[#f5f3ff] py-24 px-6 flex flex-col items-center">
        <div className="w-full max-w-[1000px]">
          <p className="text-[10px] font-bold text-[#818cf8] uppercase tracking-widest text-center mb-4">
            Everything you need
          </p>
          <h2 className="text-3xl sm:text-4xl font-extrabold text-[#111827] font-display text-center mb-12 tracking-tight">
            Built for people who can't afford to miss a thing
          </h2>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-6">
            {/* Accurate transcription */}
            <div className="bg-white rounded-2xl px-8 py-8 flex flex-col gap-4 shadow-sm border border-black/5 transition-transform duration-300 hover:-translate-y-1 hover:shadow-md">
              <div className="w-10 h-10 rounded-full bg-[#e0e7ff] text-[#6366f1] flex items-center justify-center mb-1">
                <AlignLeft size={18} strokeWidth={2.5} />
              </div>
              <h4 className="text-base font-bold text-[#111827]">Accurate transcription</h4>
              <p className="text-[14px] text-[#4b5563] leading-relaxed">
                Clean, readable text with punctuation across 40+ languages. Works on podcasts, lectures, interviews, and voice notes.
              </p>
              <div className="mt-auto pt-4">
                <span className="inline-block text-[11px] font-semibold text-[#6366f1] bg-[#eef2ff] px-3 py-1 rounded-full">
                  Avg. 98.4% accuracy
                </span>
              </div>
            </div>

            {/* Export anywhere */}
            <div className="bg-white rounded-2xl px-8 py-8 flex flex-col gap-4 shadow-sm border border-black/5 transition-transform duration-300 hover:-translate-y-1 hover:shadow-md">
              <div className="w-10 h-10 rounded-full bg-[#dcfce7] text-[#16a34a] flex items-center justify-center mb-1">
                <Check size={20} strokeWidth={3} />
              </div>
              <h4 className="text-base font-bold text-[#111827]">Export anywhere</h4>
              <p className="text-[14px] text-[#4b5563] leading-relaxed">
                Download the full transcript as a .txt file, or copy it straight into Notion, Docs, or Slack.
              </p>
              <div className="mt-auto pt-4">
                <span className="inline-block text-[11px] font-semibold text-[#16a34a] bg-[#ecfdf5] px-3 py-1 rounded-full">
                  Included on every plan
                </span>
              </div>
            </div>

            {/* AI summaries + action items */}
            <div className="bg-white rounded-2xl px-8 py-8 flex flex-col gap-4 shadow-sm border border-black/5 transition-transform duration-300 hover:-translate-y-1 hover:shadow-md">
              <div className="w-10 h-10 rounded-full bg-[#e0e7ff] text-[#6366f1] flex items-center justify-center mb-1">
                <Clock size={18} strokeWidth={2.5} />
              </div>
              <h4 className="text-base font-bold text-[#111827]">AI summaries + action items</h4>
              <p className="text-[14px] text-[#4b5563] leading-relaxed">
                Instant key points and next steps generated on demand. No prompt engineering needed.
              </p>
              <div className="mt-auto pt-4">
                <span className="inline-block text-[11px] font-semibold text-[#6366f1] bg-[#eef2ff] px-3 py-1 rounded-full">
                  SoundInked AI
                </span>
              </div>
            </div>

            {/* Speaker detection */}
            <div className="bg-white rounded-2xl px-8 py-8 flex flex-col gap-4 shadow-sm border border-black/5 transition-transform duration-300 hover:-translate-y-1 hover:shadow-md">
              <div className="w-10 h-10 rounded-full bg-[#e0e7ff] text-[#6366f1] flex items-center justify-center mb-1">
                <User size={18} strokeWidth={2.5} />
              </div>
              <h4 className="text-base font-bold text-[#111827]">Speaker detection</h4>
              <p className="text-[14px] text-[#4b5563] leading-relaxed">
                Automatically identifies and labels who said what — no manual tagging, no guessing.
              </p>
              <div className="mt-auto pt-4">
                <span className="inline-block text-[11px] font-semibold text-[#6366f1] bg-[#eef2ff] px-3 py-1 rounded-full">
                  SoundInked AI
                </span>
              </div>
            </div>
            {/* Live transcription */}
            <div className="bg-white rounded-2xl px-8 py-8 flex flex-col gap-4 shadow-sm border border-black/5 transition-transform duration-300 hover:-translate-y-1 hover:shadow-md">
              <div className="w-10 h-10 rounded-full bg-[#fee2e2] text-[#dc2626] flex items-center justify-center mb-1">
                <Radio size={18} strokeWidth={2.5} />
              </div>
              <h4 className="text-base font-bold text-[#111827]">Live transcription</h4>
              <p className="text-[14px] text-[#4b5563] leading-relaxed">
                Transcribe meetings and calls as they happen — from your mic or system audio. Survives dropped WiFi and picks up where it left off.
              </p>
              <div className="mt-auto pt-4">
                <span className="inline-block text-[11px] font-semibold text-[#dc2626] bg-[#fef2f2] px-3 py-1 rounded-full">
                  Real-time
                </span>
              </div>
            </div>

            {/* Live translation */}
            <div className="bg-white rounded-2xl px-8 py-8 flex flex-col gap-4 shadow-sm border border-black/5 transition-transform duration-300 hover:-translate-y-1 hover:shadow-md">
              <div className="w-10 h-10 rounded-full bg-[#fef3c7] text-[#d97706] flex items-center justify-center mb-1">
                <Languages size={18} strokeWidth={2.5} />
              </div>
              <h4 className="text-base font-bold text-[#111827]">Speak any language</h4>
              <p className="text-[14px] text-[#4b5563] leading-relaxed">
                Live Translator turns speech in ~99 languages into English as it's spoken. TTS Translator records, translates, and speaks your words back out loud.
              </p>
              <div className="mt-auto pt-4">
                <span className="inline-block text-[11px] font-semibold text-[#d97706] bg-[#fffbeb] px-3 py-1 rounded-full">
                  ~99 languages
                </span>
              </div>
            </div>

            {/* Voice AI agent */}
            <div className="bg-white rounded-2xl px-8 py-8 flex flex-col gap-4 shadow-sm border border-black/5 transition-transform duration-300 hover:-translate-y-1 hover:shadow-md">
              <div className="w-10 h-10 rounded-full bg-[#ede9fe] text-[#7c3aed] flex items-center justify-center mb-1">
                <Bot size={18} strokeWidth={2.5} />
              </div>
              <h4 className="text-base font-bold text-[#111827]">Your own Voice AI agent</h4>
              <p className="text-[14px] text-[#4b5563] leading-relaxed">
                Talk to an AI that talks back. Define its role, greeting, knowledge, and guardrails — then have a real spoken conversation, saved as a transcript.
              </p>
              <div className="mt-auto pt-4">
                <span className="inline-block text-[11px] font-semibold text-[#7c3aed] bg-[#f5f3ff] px-3 py-1 rounded-full">
                  Pro plan
                </span>
              </div>
            </div>

            {/* AI coaching */}
            <div className="bg-white rounded-2xl px-8 py-8 flex flex-col gap-4 shadow-sm border border-black/5 transition-transform duration-300 hover:-translate-y-1 hover:shadow-md">
              <div className="w-10 h-10 rounded-full bg-[#dbeafe] text-[#2563eb] flex items-center justify-center mb-1">
                <MessagesSquare size={18} strokeWidth={2.5} />
              </div>
              <h4 className="text-base font-bold text-[#111827]">Live AI coaching</h4>
              <p className="text-[14px] text-[#4b5563] leading-relaxed">
                Real-time suggestions during interviews, sales calls, and discovery calls — fed by your own knowledge base, whispering the next best question.
              </p>
              <div className="mt-auto pt-4">
                <span className="inline-block text-[11px] font-semibold text-[#2563eb] bg-[#eff6ff] px-3 py-1 rounded-full">
                  Creator &amp; Pro
                </span>
              </div>
            </div>
          </div>

          {/* Works For Section */}
          <div className="mt-14 w-full">
            <p className="text-[11px] font-bold text-[#64748b] uppercase tracking-widest mb-5">
              Works for
            </p>
            <div className="flex flex-wrap gap-3">
              {['Podcast episodes', 'Meeting recordings', 'YouTube videos', 'Lectures & courses', 'Voice memos', 'Interviews', 'Webinars', 'Multilingual calls', 'Sales & discovery calls', 'Interview practice'].map((tag) => (
                <span key={tag} className="px-5 py-2 text-[13px] font-medium text-[#64748b] border border-[#e2e8f0] rounded-full bg-white hover:border-[#cbd5e1] transition-colors cursor-default">
                  {tag}
                </span>
              ))}
            </div>
          </div>
        </div>
      </section>
      
      <div className="w-full max-w-[1200px] mx-auto px-6 py-12 flex flex-col items-center">

      {/* Pricing Section — hidden for logged-in users */}
      {!user && <section className="w-full max-w-4xl py-24">
        <p className="text-[10px] font-bold text-primary uppercase tracking-widest text-center mb-4">Pricing</p>
        <h2 className="text-3xl sm:text-4xl font-extrabold text-on-surface font-display text-center mb-3 tracking-tight">
          Simple monthly plans, honest credits
        </h2>
        <p className="text-sm text-on-surface-variant text-center mb-4 max-w-sm mx-auto">
          1 credit = 10 min of file transcription (5 min live). Cancel anytime — add-on credits never expire.
        </p>
        <p className="text-xs font-semibold text-primary text-center mb-12">
          ✦ Every new account starts with a 7-day free trial — all features unlocked
        </p>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-6 items-stretch">
          {/* Starter */}
          <div className="bg-[#fcfcfd] border border-[#e5e7eb] rounded-2xl px-6 py-8 flex flex-col transition-all duration-300 hover:-translate-y-1 hover:shadow-lg">
            <h4 className="text-sm font-bold text-on-surface mb-2">Starter</h4>
            <div className="text-4xl font-extrabold text-on-surface tracking-tight mb-2">$9.99<span className="text-base font-semibold text-[#9ca3af]">/mo</span></div>
            <p className="text-xs text-[#9ca3af] font-medium mb-1">600 credits/month (100 hrs file · 50 hrs live) + 6 free daily credits</p>
            <p className="text-xs text-[#818cf8] font-medium mb-8">Live transcription in 100+ languages</p>
            <div className="space-y-3 mb-8 flex-1">
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-primary text-xs">✓</span> File, URL & Live Transcription
              </div>
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-primary text-xs">✓</span> Live Translator — real-time speech translation
              </div>
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-primary text-xs">✓</span> 5 AI-assistant previews per week
              </div>
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-primary text-xs">✓</span> 20 free Studio AI cards per day
              </div>
            </div>
            <button
              onClick={() => navigate('/signup')}
              className="w-full py-3 text-sm font-semibold text-[#5a55d1] bg-transparent border border-[#c7d2fe] rounded-lg hover:bg-[#e0e7ff] transition-colors"
            >
              Get started
            </button>
          </div>

          {/* Creator */}
          <div className="relative bg-[#5a55d1] text-white rounded-2xl px-6 py-8 flex flex-col transition-all duration-300 md:-translate-y-2 hover:-translate-y-3 shadow-xl">
            <div className="absolute top-4 left-6 bg-[#ffffff33] text-white text-[10px] font-bold uppercase tracking-widest py-1 px-3 rounded-full backdrop-blur-sm">
              Most popular
            </div>
            <h4 className="text-sm font-bold text-white mb-2 mt-8">Creator</h4>
            <div className="text-4xl font-extrabold text-white tracking-tight mb-2">$19.99<span className="text-base font-semibold text-white/60">/mo</span></div>
            <p className="text-xs text-white/70 font-medium mb-1">1,300 credits/month (216 hrs file · 108 hrs live) + 6 free daily credits</p>
            <p className="text-xs text-[#a5b4fc] font-medium mb-8">Your live sessions get an AI brain — and an API</p>
            <div className="space-y-3 mb-8 flex-1">
              <div className="flex items-center gap-2 text-sm text-white/90">
                <span className="text-white text-xs">✓</span> Everything in Starter
              </div>
              <div className="flex items-center gap-2 text-sm text-white/90">
                <span className="text-white text-xs">✓</span> AI assistant — unlimited & free in live sessions
              </div>
              <div className="flex items-center gap-2 text-sm text-white/90">
                <span className="text-white text-xs">✓</span> TTS Translator — record, translate & speak
              </div>
              <div className="flex items-center gap-2 text-sm text-white/90">
                <span className="text-white text-xs">✓</span> Public API + webhooks (n8n, Zapier)
              </div>
              <div className="flex items-center gap-2 text-sm text-white/90">
                <span className="text-white text-xs">✓</span> 50 free Studio AI cards per day
              </div>
            </div>
            <button
              onClick={() => navigate('/signup')}
              className="w-full py-3 text-sm font-semibold text-[#5a55d1] bg-white rounded-lg hover:bg-gray-50 transition-all shadow-sm"
            >
              Get it now
            </button>
          </div>

          {/* Pro */}
          <div className="bg-[#fcfcfd] border border-[#e5e7eb] rounded-2xl px-6 py-8 flex flex-col transition-all duration-300 hover:-translate-y-1 hover:shadow-lg">
            <h4 className="text-sm font-bold text-on-surface mb-2">Pro</h4>
            <div className="text-4xl font-extrabold text-on-surface tracking-tight mb-2">$29.99<span className="text-base font-semibold text-[#9ca3af]">/mo</span></div>
            <p className="text-xs text-[#9ca3af] font-medium mb-1">2,000 credits/month (333 hrs file · 166 hrs live) + 6 free daily credits</p>
            <p className="text-xs text-[#818cf8] font-medium mb-8">For power users and builders</p>
            <div className="space-y-3 mb-8 flex-1">
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-[#5a55d1] text-xs">✓</span> Everything in Creator
              </div>
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-[#5a55d1] text-xs">✓</span> Voice AI — voice agent via the API
              </div>
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-[#5a55d1] text-xs">✓</span> 100 free Studio AI cards per day
              </div>
              <div className="flex items-center gap-2 text-sm text-on-surface-variant">
                <span className="text-[#5a55d1] text-xs">✓</span> Top priority & up to 7 concurrent services
              </div>
            </div>
            <button
              onClick={() => navigate('/signup')}
              className="w-full py-3 text-sm font-semibold text-white bg-[#5a55d1] rounded-lg hover:brightness-110 transition-colors"
            >
              Get it now
            </button>
          </div>
        </div>
        <p className="text-center text-xs text-gray-400 mt-6">
          Free tier included: 6 credits (1 hour) of file &amp; URL transcription daily, forever. Studio AI cards come with your 7-day trial and every paid plan.
        </p>
      </section>}
      </div>

      {/* CTA Footer */}
      <section className="w-full bg-[#5a55d1] py-20 px-6 text-center text-white">
        <h2 className="text-3xl sm:text-4xl font-extrabold font-display tracking-tight mb-4 text-white">
          Stop re-listening. Start working.
        </h2>
        <p className="text-[15px] text-white/90 max-w-xl mx-auto leading-relaxed mb-3">
          Join 50,000+ researchers, consultants, and creators who've reclaimed hours every week.
        </p>
        <div className="flex items-center justify-center gap-1 mb-8 text-xs text-[#c7d2fe]">
          <span className="text-[#fbbf24]">★★★★★</span>
          <span>4.9 rating - No credit card required - Results in under 60 seconds</span>
        </div>
        <button
          onClick={() => navigate(user ? '/' : '/signup')}
          className="px-8 py-3 text-sm font-semibold text-white bg-transparent border border-white/40 rounded-lg hover:bg-white/10 transition-all mb-4"
        >
          Upload your first recording — it's free &rarr;
        </button>
        <p className="text-xs text-[#a5b4fc]">
          Takes 30 seconds to sign up. Cancel anytime.
        </p>
      </section>
    </div>
  );
}
