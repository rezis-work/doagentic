import { useCallback, useEffect, useRef, useState } from 'react'
import {
  Bookmark,
  CalendarPlus,
  Check,
  Clock,
  ExternalLink,
  Film,
  Heart,
  Loader2,
  Play,
  Plus,
  Search,
  Sparkles,
  Star,
  ThumbsDown,
  Trash2,
  Tv,
  X,
} from 'lucide-react'
import {
  api,
  type MovieItem,
  type MovieSearchResult,
  type MovieTasteProfile,
} from '../api/client'
import { useI18n } from '../i18n/LanguageContext'
import { VoiceRecorderButton } from './VoiceRecorderButton'

interface MoviesWorkspaceProps {
  onClose?: () => void
}

const MOOD_CHIPS_EN = [
  { label: "Tonight's Best Pick", prompt: 'Curate the absolute best movies matching my taste for tonight' },
  { label: 'Mind-Bending Sci-Fi', prompt: 'Mind-bending, emotionally powerful sci-fi thrillers' },
  { label: 'Hidden Gems', prompt: 'Underrated hidden gems with phenomenal storytelling and twists' },
  { label: 'Date Night', prompt: 'Warm, stylish, engaging date-night movies both people will love' },
  { label: 'Under 100 Min', prompt: 'Tight, gripping movies under 100 minutes with zero filler' },
  { label: 'Binge Series', prompt: 'Addictive, prestige limited series I will want to binge immediately' },
]

const MOOD_CHIPS_KA = [
  { label: 'დღეს საღამოსთვის', prompt: 'შემირჩიე საუკეთესო ფილმები ჩემი გემოვნებით დღეს საღამოსთვის' },
  { label: 'ჩამთრევი თრილერი', prompt: 'ძლიერი სიუჟეტის მქონე ჩამთრევი ფსიქოლოგიური თრილერები და sci-fi' },
  { label: 'დამალული მარგალიტები', prompt: 'ნაკლებად ცნობილი, მაგრამ გენიალური ფილმები მოულოდნელი ფინალით' },
  { label: 'საღამო წყვილისთვის', prompt: 'ლამაზი, სასიამოვნო და ჩამთრევი ფილმები ორისთვის საყურებლად' },
  { label: '100 წუთამდე', prompt: 'დინამიკური, მოკლე და ძალიან მაგარი ფილმები 100 წუთამდე' },
  { label: 'ტოპ სერიალები', prompt: 'საუკეთესო მინი-სერიალები, რომლებსაც ერთ ამოსუნთქვაში ვუყურებ' },
]

export function MoviesWorkspace({ onClose }: MoviesWorkspaceProps) {
  const { lang } = useI18n()
  const isKa = lang === 'ka'

  const [subTab, setSubTab] = useState<'discover' | 'library' | 'taste'>('discover')
  const [libraryFilter, setLibraryFilter] = useState<'loved' | 'watchlist' | 'watched'>('loved')
  const [mediaFilter, setMediaFilter] = useState<'any' | 'movie' | 'series'>('any')

  const [loading, setLoading] = useState(true)
  const [profile, setProfile] = useState<MovieTasteProfile | null>(null)
  const [movies, setMovies] = useState<MovieItem[]>([])

  const [prompt, setPrompt] = useState('')
  const [curating, setCurating] = useState(false)
  const [agentBanner, setAgentBanner] = useState<string | null>(null)
  const [errMsg, setErrMsg] = useState<string | null>(null)
  const [busyMovieId, setBusyMovieId] = useState<string | null>(null)

  // Live IMDb autocomplete search for adding favorites
  const [searchQ, setSearchQ] = useState('')
  const [searching, setSearching] = useState(false)
  const [searchResults, setSearchResults] = useState<MovieSearchResult[]>([])
  const [addingImdbId, setAddingImdbId] = useState<string | null>(null)
  const searchTimerRef = useRef<number | null>(null)

  // Editable Taste DNA fields
  const [tasteNotes, setTasteNotes] = useState('')
  const [favGenresText, setFavGenresText] = useState('')
  const [disGenresText, setDisGenresText] = useState('')
  const [savingProfile, setSavingProfile] = useState(false)

  const syncProfileInputs = useCallback((p: MovieTasteProfile) => {
    setTasteNotes(p.taste_notes || '')
    setFavGenresText((p.favorite_genres || []).join(', '))
    setDisGenresText((p.disliked_genres || []).join(', '))
  }, [])

  const loadSnapshot = useCallback(async () => {
    setLoading(true)
    setErrMsg(null)
    try {
      const snap = await api.getMovies()
      setProfile(snap.profile)
      setMovies(snap.movies ?? [])
      syncProfileInputs(snap.profile)
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : 'Failed to load Cinema Concierge')
    } finally {
      setLoading(false)
    }
  }, [syncProfileInputs])

  useEffect(() => {
    void loadSnapshot()
  }, [loadSnapshot])

  // Debounced live IMDb search
  useEffect(() => {
    if (searchTimerRef.current) window.clearTimeout(searchTimerRef.current)
    const q = searchQ.trim()
    if (q.length < 2) {
      setSearchResults([])
      setSearching(false)
      return
    }
    setSearching(true)
    searchTimerRef.current = window.setTimeout(() => {
      api
        .searchMovies(q)
        .then((res) => setSearchResults(res.results || []))
        .catch(() => setSearchResults([]))
        .finally(() => setSearching(false))
    }, 320)
    return () => {
      if (searchTimerRef.current) window.clearTimeout(searchTimerRef.current)
    }
  }, [searchQ])

  const handleSuggest = async (customPrompt?: string) => {
    const q = (customPrompt ?? prompt).trim()
    setCurating(true)
    setErrMsg(null)
    setAgentBanner(null)
    try {
      const res = await api.suggestMovies({
        prompt: q,
        media_type: mediaFilter,
        count: 5,
      })
      setProfile(res.profile)
      syncProfileInputs(res.profile)
      const fresh = await api.getMovies()
      setMovies(fresh.movies ?? [])
      setAgentBanner(res.agent_reply || (isKa ? 'ახალი ფილმები მზადაა!' : 'Fresh personalized picks ready!'))
      setPrompt('')
      setSubTab('discover')
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : 'Could not curate movies')
    } finally {
      setCurating(false)
    }
  }

  const handleAddFromSearch = async (
    hit: MovieSearchResult,
    reaction: 'loved' | 'none',
    status: 'watched' | 'watchlist',
  ) => {
    setAddingImdbId(hit.imdb_id)
    setErrMsg(null)
    try {
      const snap = await api.addFavoriteMovie({
        title: hit.title,
        imdb_id: hit.imdb_id,
        media_type: hit.media_type,
        year: hit.year ?? null,
        poster_url: hit.poster_url || null,
        status,
        reaction,
      })
      setProfile(snap.profile)
      setMovies(snap.movies ?? [])
      syncProfileInputs(snap.profile)
      setSearchQ('')
      setSearchResults([])
      setAgentBanner(
        reaction === 'loved'
          ? isKa
            ? `❤️ „${hit.title}“ დაემატა საყვარელ ფილმებში — შემდეგი რჩევები უფრო ზუსტი იქნება!`
            : `❤️ Saved “${hit.title}” as Loved — your future recommendations just got smarter!`
          : isKa
            ? `🔖 „${hit.title}“ დაემატა საყურებელ სიაში!`
            : `🔖 Added “${hit.title}” to your Watchlist!`,
      )
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : 'Could not add movie')
    } finally {
      setAddingImdbId(null)
    }
  }

  const handleReact = async (
    movie: MovieItem,
    patch: { status?: MovieItem['status']; reaction?: MovieItem['reaction'] },
    feedback?: string,
  ) => {
    setBusyMovieId(movie.id)
    setErrMsg(null)
    try {
      const snap = await api.updateMovie(movie.id, patch)
      setProfile(snap.profile)
      setMovies(snap.movies ?? [])
      syncProfileInputs(snap.profile)
      if (feedback) setAgentBanner(feedback)
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : 'Could not update movie')
    } finally {
      setBusyMovieId(null)
    }
  }

  const handleScheduleNight = async (movie: MovieItem) => {
    setBusyMovieId(movie.id)
    setErrMsg(null)
    try {
      const res = await api.scheduleMovieNight(movie.id, { time_local: '21:00' })
      setMovies((prev) => prev.map((m) => (m.id === movie.id ? res.movie : m)))
      setAgentBanner(res.agent_reply)
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : 'Could not schedule movie night')
    } finally {
      setBusyMovieId(null)
    }
  }

  const handleDeleteMovie = async (movieId: string) => {
    setBusyMovieId(movieId)
    try {
      await api.deleteMovie(movieId)
      setMovies((prev) => prev.filter((m) => m.id !== movieId))
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : 'Could not delete movie')
    } finally {
      setBusyMovieId(null)
    }
  }

  const handleSaveTasteProfile = async () => {
    setSavingProfile(true)
    setErrMsg(null)
    try {
      const parseList = (s: string) =>
        s
          .split(',')
          .map((x) => x.trim())
          .filter(Boolean)
      const updated = await api.updateMovieProfile({
        favorite_genres: parseList(favGenresText),
        disliked_genres: parseList(disGenresText),
        taste_notes: tasteNotes.trim(),
      })
      setProfile(updated)
      syncProfileInputs(updated)
      setAgentBanner(
        isKa
          ? '✨ შენი კინო-გემოვნების პროფილი შენახულია!'
          : '✨ Taste DNA updated — next recommendations will match it!',
      )
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : 'Could not save taste profile')
    } finally {
      setSavingProfile(false)
    }
  }

  const suggestedMovies = movies.filter((m) => m.status === 'suggested')
  const lovedMovies = movies.filter((m) => m.reaction === 'loved')
  const watchlistMovies = movies.filter((m) => m.status === 'watchlist')
  const watchedMovies = movies.filter((m) => m.status === 'watched')

  const libraryMovies =
    libraryFilter === 'loved'
      ? lovedMovies
      : libraryFilter === 'watchlist'
        ? watchlistMovies
        : watchedMovies

  const moodChips = isKa ? MOOD_CHIPS_KA : MOOD_CHIPS_EN

  return (
    <div className="w-full min-w-0 space-y-4">
      {/* Header Card */}
      <div className="rounded-2xl border border-rose-400/25 bg-gradient-to-br from-[#17131D] via-[#12141C] to-[#101218] p-4 sm:p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-2xl border border-rose-400/35 bg-rose-500/15 text-rose-200">
              <Film className="h-5 w-5" />
            </div>
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="text-lg font-semibold text-[#F4F2EC]">
                  {isKa ? 'კინო კონსიერჟი' : 'Cinema Concierge'}
                </h2>
                <span className="rounded-full border border-rose-400/30 bg-rose-400/10 px-2 py-0.5 font-mono text-[10px] text-rose-200">
                  IMDb · YouTube · AI Taste DNA
                </span>
              </div>
              <p className="mt-0.5 text-xs text-zinc-400">
                {isKa
                  ? 'AI იმახსოვრებს რა ფილმები გიყვარს და ყოველ ჯერზე უფრო ზუსტად გირჩევს.'
                  : 'Saves what you truly love and sharpens every future movie & series recommendation.'}
              </p>
            </div>
          </div>

          {onClose && (
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg p-1.5 text-zinc-400 transition hover:bg-white/10 hover:text-white"
            >
              <X className="h-4 w-4" />
            </button>
          )}
        </div>

        {/* Sub-Tabs */}
        <div className="mt-4 flex flex-wrap gap-1.5">
          {[
            {
              id: 'discover' as const,
              label: isKa
                ? `შენთვის (${suggestedMovies.length})`
                : `For You (${suggestedMovies.length})`,
              icon: Sparkles,
            },
            {
              id: 'library' as const,
              label: isKa
                ? `ჩემი სია (${lovedMovies.length} ❤️ · ${watchlistMovies.length} 🔖)`
                : `My Library (${lovedMovies.length} ❤️ · ${watchlistMovies.length} 🔖)`,
              icon: Heart,
            },
            {
              id: 'taste' as const,
              label: isKa ? 'გემოვნების DNA' : 'Taste DNA',
              icon: Star,
            },
          ].map((tb) => {
            const Icon = tb.icon
            const active = subTab === tb.id
            return (
              <button
                key={tb.id}
                type="button"
                onClick={() => setSubTab(tb.id)}
                className={`inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-medium transition ${
                  active
                    ? 'bg-rose-500/20 text-rose-100 ring-1 ring-rose-400/40'
                    : 'bg-white/[0.04] text-zinc-400 hover:bg-white/[0.08] hover:text-zinc-200'
                }`}
              >
                <Icon className="h-3.5 w-3.5" />
                <span>{tb.label}</span>
              </button>
            )
          })}
        </div>
      </div>

      {/* Feedback Banners */}
      {agentBanner && (
        <div className="flex items-center justify-between gap-2 rounded-xl border border-emerald-400/30 bg-emerald-400/10 px-3.5 py-2.5 text-xs text-emerald-100">
          <span>{agentBanner}</span>
          <button
            type="button"
            onClick={() => setAgentBanner(null)}
            className="text-emerald-300/70 hover:text-emerald-100"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}
      {errMsg && (
        <div className="rounded-xl border border-rose-400/35 bg-rose-500/10 px-3.5 py-2.5 text-xs text-rose-200">
          {errMsg}
        </div>
      )}

      {/* ---------- TAB 1: FOR YOU (AI CURATION) ---------- */}
      {subTab === 'discover' && (
        <div className="space-y-4">
          {/* Prompt & Mood Composer */}
          <div className="rounded-2xl border border-white/[0.09] bg-[#12151E] p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="font-mono text-[10px] uppercase tracking-widest text-zinc-400">
                {isKa ? 'რა განწყობაზე ხარ?' : 'What are you in the mood for?'}
              </p>
              <div className="flex gap-1">
                {(
                  [
                    { id: 'any', label: isKa ? 'ყველა' : 'All' },
                    { id: 'movie', label: isKa ? 'ფილმები' : 'Movies' },
                    { id: 'series', label: isKa ? 'სერიალები' : 'Series' },
                  ] as const
                ).map((mf) => (
                  <button
                    key={mf.id}
                    type="button"
                    onClick={() => setMediaFilter(mf.id)}
                    className={`rounded-full px-2.5 py-0.5 text-[10px] font-medium transition ${
                      mediaFilter === mf.id
                        ? 'bg-rose-500/25 text-rose-100'
                        : 'bg-white/[0.04] text-zinc-400 hover:text-zinc-200'
                    }`}
                  >
                    {mf.label}
                  </button>
                ))}
              </div>
            </div>

            <div className="mt-2.5 flex items-center gap-2">
              <input
                type="text"
                value={prompt}
                onChange={(e) => setPrompt(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !curating) void handleSuggest()
                }}
                placeholder={
                  isKa
                    ? 'მაგ: Interstellar-ის მსგავსი ჩამთრევი ფილმი, ან უბრალოდ დააჭირე შერჩევას...'
                    : 'e.g. Dark sci-fi thriller like Interstellar & Severance, or leave blank for Tonight’s Best...'
                }
                className="min-w-0 flex-1 rounded-xl border border-white/10 bg-[#0B0D13] px-3.5 py-2.5 text-sm text-[#F4F2EC] placeholder-zinc-500 outline-none focus:border-rose-400/50"
              />
              <VoiceRecorderButton
                disabled={curating}
                onTranscript={(txt) => setPrompt((prev) => (prev ? `${prev} ${txt}` : txt))}
              />
              <button
                type="button"
                disabled={curating}
                onClick={() => void handleSuggest()}
                className="inline-flex shrink-0 items-center gap-1.5 rounded-xl bg-rose-500 px-4 py-2.5 text-xs font-semibold text-white transition hover:bg-rose-400 disabled:opacity-50"
              >
                {curating ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <Sparkles className="h-4 w-4" />
                )}
                <span>{curating ? (isKa ? 'ვარჩევ...' : 'Curating...') : isKa ? 'მირჩიე' : 'Curate Picks'}</span>
              </button>
            </div>

            {/* 1-Tap Mood Pills */}
            <div className="mt-3 flex flex-wrap gap-1.5">
              {moodChips.map((chip) => (
                <button
                  key={chip.label}
                  type="button"
                  disabled={curating}
                  onClick={() => void handleSuggest(chip.prompt)}
                  className="rounded-full border border-white/10 bg-white/[0.03] px-2.5 py-1 text-[11px] text-zinc-300 transition hover:border-rose-400/35 hover:bg-rose-500/10 hover:text-rose-100 disabled:opacity-40"
                >
                  {chip.label}
                </button>
              ))}
            </div>

            {/* Quick Taste Seed Nudge when user has 0 loved movies */}
            {lovedMovies.length === 0 && !loading && (
              <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-300/20 bg-amber-300/[0.06] px-3 py-2 text-[11px] text-amber-100">
                <span>
                  {isKa
                    ? '💡 დაამატე 2–3 საყვარელი ფილმი, რომ AI-მ შენი ზუსტი გემოვნება ისწავლოს!'
                    : '💡 Tip: Add 2–3 movies you already love in My Library so your agent learns your exact taste DNA!'}
                </span>
                <button
                  type="button"
                  onClick={() => setSubTab('library')}
                  className="shrink-0 rounded-lg bg-amber-300/20 px-2.5 py-1 font-semibold text-amber-200 hover:bg-amber-300/30"
                >
                  {isKa ? '+ დამატება' : '+ Add Favorites'}
                </button>
              </div>
            )}
          </div>

          {/* Curated Movie Poster Grid */}
          {loading ? (
            <div className="flex items-center justify-center py-12 text-zinc-400">
              <Loader2 className="h-5 w-5 animate-spin" />
            </div>
          ) : suggestedMovies.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-white/12 bg-[#11141C] p-8 text-center">
              <Film className="mx-auto h-8 w-8 text-rose-300/70" />
              <p className="mt-3 text-sm font-medium text-[#F4F2EC]">
                {isKa ? 'მზად ვარ შენთვის ფილმების შესარჩევად' : 'Ready to curate your personal cinema picks'}
              </p>
              <p className="mt-1 text-xs text-zinc-400">
                {isKa
                  ? 'აირჩიე განწყობა ზემოთ ან დააჭირე „მირჩიე“ — რეალური პოსტერებით და YouTube ტრეილერებით.'
                  : 'Tap any mood pill above or click Curate Picks for real posters, trailers & personalized pitches.'}
              </p>
            </div>
          ) : (
            <div className="grid gap-4 md:grid-cols-2">
              {suggestedMovies.map((movie) => (
                <MovieCard
                  key={movie.id}
                  movie={movie}
                  isKa={isKa}
                  busy={busyMovieId === movie.id}
                  onLove={() =>
                    void handleReact(
                      movie,
                      { reaction: 'loved', status: 'watched' },
                      isKa
                        ? `❤️ „${movie.title}“ შეინახა საყვარლებში — AI-მ დაიმახსოვრა!`
                        : `❤️ Loved “${movie.title}” — taste DNA updated!`,
                    )
                  }
                  onWatchlist={() =>
                    void handleReact(
                      movie,
                      { status: 'watchlist' },
                      isKa
                        ? `🔖 „${movie.title}“ დაემატა საყურებელ სიაში!`
                        : `🔖 Saved “${movie.title}” to Watchlist!`,
                    )
                  }
                  onWatched={() =>
                    void handleReact(
                      movie,
                      { status: 'watched', reaction: movie.reaction === 'none' ? 'liked' : movie.reaction },
                      isKa
                        ? `✓ „${movie.title}“ მოინიშნა ნანახად!`
                        : `✓ Marked “${movie.title}” as Watched!`,
                    )
                  }
                  onDismiss={() =>
                    void handleReact(
                      movie,
                      { reaction: 'disliked', status: 'dismissed' },
                      isKa
                        ? `👎 გასაგებია — მსგავსს აღარ შემოგთავაზებ.`
                        : `👎 Got it — I'll steer away from picks like “${movie.title}”.`,
                    )
                  }
                  onSchedule={() => void handleScheduleNight(movie)}
                />
              ))}
            </div>
          )}
        </div>
      )}

      {/* ---------- TAB 2: MY LIBRARY + INSTANT FAVORITES SEARCH ---------- */}
      {subTab === 'library' && (
        <div className="space-y-4">
          {/* Instant Live IMDb Search to Teach Your Agent */}
          <div className="rounded-2xl border border-white/[0.09] bg-[#12151E] p-4">
            <p className="font-mono text-[10px] uppercase tracking-widest text-zinc-400">
              {isKa
                ? 'დაამატე ფილმები/სერიალები რომლებიც გიყვარს (IMDb ძიება)'
                : 'Teach Your Agent — Add Movies & Series You Love (Live IMDb)'}
            </p>
            <div className="relative mt-2">
              <Search className="pointer-events-none absolute top-1/2 left-3.5 h-4 w-4 -translate-y-1/2 text-zinc-500" />
              <input
                type="text"
                value={searchQ}
                onChange={(e) => setSearchQ(e.target.value)}
                placeholder={
                  isKa
                    ? 'ჩაწერე ფილმის სახელი (მაგ: Interstellar, Parasite, Dark)...'
                    : 'Type any movie or series (e.g. Interstellar, Parasite, Severance)...'
                }
                className="w-full rounded-xl border border-white/10 bg-[#0B0D13] py-2.5 pr-9 pl-10 text-sm text-[#F4F2EC] placeholder-zinc-500 outline-none focus:border-rose-400/50"
              />
              {searching && (
                <Loader2 className="absolute top-1/2 right-3 h-4 w-4 -translate-y-1/2 animate-spin text-rose-300" />
              )}
            </div>

            {searchResults.length > 0 && (
              <div className="mt-2.5 divide-y divide-white/[0.06] overflow-hidden rounded-xl border border-white/10 bg-[#0C0E14]">
                {searchResults.map((hit) => {
                  const busy = addingImdbId === hit.imdb_id
                  return (
                    <div key={hit.imdb_id} className="flex items-center justify-between gap-3 p-2.5">
                      <div className="flex min-w-0 items-center gap-3">
                        {hit.poster_url ? (
                          <img
                            src={hit.poster_url}
                            alt={hit.title}
                            className="h-12 w-8 shrink-0 rounded-md object-cover bg-white/5"
                          />
                        ) : (
                          <div className="flex h-12 w-8 shrink-0 items-center justify-center rounded-md bg-white/5 text-zinc-500">
                            <Film className="h-4 w-4" />
                          </div>
                        )}
                        <div className="min-w-0">
                          <p className="truncate text-xs font-semibold text-[#F4F2EC]">
                            {hit.title}{' '}
                            {hit.year && <span className="font-normal text-zinc-400">({hit.year})</span>}
                          </p>
                          <p className="truncate text-[11px] text-zinc-500">
                            {hit.media_type === 'series' ? 'TV Series' : 'Movie'}
                            {hit.cast_summary ? ` · ${hit.cast_summary}` : ''}
                          </p>
                        </div>
                      </div>

                      <div className="flex shrink-0 items-center gap-1.5">
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => void handleAddFromSearch(hit, 'loved', 'watched')}
                          className="inline-flex items-center gap-1 rounded-lg bg-rose-500/20 px-2.5 py-1.5 text-[11px] font-semibold text-rose-200 transition hover:bg-rose-500/35 disabled:opacity-50"
                        >
                          {busy ? <Loader2 className="h-3 w-3 animate-spin" /> : <Heart className="h-3 w-3 fill-rose-400 text-rose-400" />}
                          <span>{isKa ? 'მიყვარს' : 'Love'}</span>
                        </button>
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => void handleAddFromSearch(hit, 'none', 'watchlist')}
                          className="inline-flex items-center gap-1 rounded-lg border border-white/10 bg-white/[0.04] px-2.5 py-1.5 text-[11px] text-zinc-200 transition hover:bg-white/[0.1] disabled:opacity-50"
                        >
                          <Plus className="h-3 w-3" />
                          <span>{isKa ? 'სიაში' : 'Watchlist'}</span>
                        </button>
                      </div>
                    </div>
                  )
                })}
              </div>
            )}
          </div>

          {/* Library Filter Pills */}
          <div className="flex flex-wrap gap-1.5">
            {[
              { id: 'loved' as const, label: isKa ? `❤️ საყვარელი (${lovedMovies.length})` : `❤️ Loved (${lovedMovies.length})` },
              { id: 'watchlist' as const, label: isKa ? `🔖 საყურებელი (${watchlistMovies.length})` : `🔖 Watchlist (${watchlistMovies.length})` },
              { id: 'watched' as const, label: isKa ? `✓ ნანახი (${watchedMovies.length})` : `✓ Watched (${watchedMovies.length})` },
            ].map((f) => (
              <button
                key={f.id}
                type="button"
                onClick={() => setLibraryFilter(f.id)}
                className={`rounded-full border px-3 py-1 text-xs font-medium transition ${
                  libraryFilter === f.id
                    ? 'border-rose-400/45 bg-rose-500/15 text-rose-100'
                    : 'border-white/10 bg-white/[0.03] text-zinc-400 hover:text-white'
                }`}
              >
                {f.label}
              </button>
            ))}
          </div>

          {libraryMovies.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-white/10 bg-[#11141C] p-7 text-center text-xs text-zinc-400">
              {isKa
                ? 'ეს სია ჯერ ცარიელია — მოძებნე ზემოთ შენი საყვარელი ფილმები!'
                : 'Empty so far — search above to add your favorite movies or bookmark picks from For You!'}
            </div>
          ) : (
            <div className="grid gap-4 md:grid-cols-2">
              {libraryMovies.map((movie) => (
                <MovieCard
                  key={movie.id}
                  movie={movie}
                  isKa={isKa}
                  busy={busyMovieId === movie.id}
                  compactLibrary
                  onLove={() =>
                    void handleReact(
                      movie,
                      { reaction: movie.reaction === 'loved' ? 'none' : 'loved', status: 'watched' },
                    )
                  }
                  onWatchlist={() => void handleReact(movie, { status: 'watchlist' })}
                  onWatched={() => void handleReact(movie, { status: 'watched' })}
                  onSchedule={() => void handleScheduleNight(movie)}
                  onDelete={() => void handleDeleteMovie(movie.id)}
                />
              ))}
            </div>
          )}
        </div>
      )}

      {/* ---------- TAB 3: TASTE DNA PROFILE ---------- */}
      {subTab === 'taste' && profile && (
        <div className="space-y-4 rounded-2xl border border-white/[0.09] bg-[#12151E] p-5">
          <div>
            <p className="font-mono text-[10px] uppercase tracking-widest text-rose-300">
              {isKa ? 'AI-ის მიერ ნასწავლი შენი კინო DNA' : 'AI-Learned Cinema Taste DNA'}
            </p>
            <p className="mt-1.5 text-sm leading-relaxed text-[#F4F2EC]">
              {profile.taste_summary ||
                (isKa
                  ? 'დაამატე რამდენიმე საყვარელი ფილმი ან შეაფასე რეკომენდაციები — შენი გემოვნების DNA ავტომატურად შეიქმნება.'
                  : 'Love a few movies or run your first curation — your agent will distill your personal cinema DNA here.')}
            </p>
          </div>

          {profile.favorite_directors && profile.favorite_directors.length > 0 && (
            <div>
              <p className="font-mono text-[10px] uppercase tracking-widest text-zinc-500">
                {isKa ? 'საყვარელი რეჟისორები' : 'Favorite Directors'}
              </p>
              <div className="mt-2 flex flex-wrap gap-1.5">
                {profile.favorite_directors.map((d) => (
                  <span
                    key={d}
                    className="rounded-full border border-amber-300/30 bg-amber-300/10 px-2.5 py-0.5 text-xs text-amber-200"
                  >
                    {d}
                  </span>
                ))}
              </div>
            </div>
          )}

          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block font-mono text-[10px] uppercase tracking-wider text-zinc-400">
                {isKa ? 'საყვარელი ჟანრები (მძიმით)' : 'Favorite Genres (comma-separated)'}
              </label>
              <input
                type="text"
                value={favGenresText}
                onChange={(e) => setFavGenresText(e.target.value)}
                placeholder="Sci-Fi, Thriller, Drama, Neo-Noir"
                className="w-full rounded-xl border border-white/10 bg-[#0B0D13] px-3 py-2 text-xs text-[#F4F2EC] outline-none focus:border-rose-400/50"
              />
            </div>

            <div>
              <label className="mb-1 block font-mono text-[10px] uppercase tracking-wider text-zinc-400">
                {isKa ? 'არასასურველი ჟანრები (მძიმით)' : 'Avoid Genres (comma-separated)'}
              </label>
              <input
                type="text"
                value={disGenresText}
                onChange={(e) => setDisGenresText(e.target.value)}
                placeholder="Jump-scare Horror, Slapstick"
                className="w-full rounded-xl border border-white/10 bg-[#0B0D13] px-3 py-2 text-xs text-[#F4F2EC] outline-none focus:border-rose-400/50"
              />
            </div>
          </div>

          <div>
            <label className="mb-1 block font-mono text-[10px] uppercase tracking-wider text-zinc-400">
              {isKa ? 'პირადი შენიშვნები აგენტისთვის' : 'Personal Taste Notes for Your Agent'}
            </label>
            <textarea
              rows={3}
              value={tasteNotes}
              onChange={(e) => setTasteNotes(e.target.value)}
              placeholder={
                isKa
                  ? 'მაგ: მიყვარს ნოლანი, ვილნევი, კორეული თრილერები და ძლიერი საუნდტრეკები. არ მიყვარს ბანალური კომედიები.'
                  : 'e.g. Love Nolan, Villeneuve, A24 mind-benders, Korean thrillers, and great soundtracks. Skip cheesy rom-coms.'
              }
              className="w-full rounded-xl border border-white/10 bg-[#0B0D13] px-3 py-2 text-xs text-[#F4F2EC] outline-none focus:border-rose-400/50"
            />
          </div>

          <button
            type="button"
            disabled={savingProfile}
            onClick={() => void handleSaveTasteProfile()}
            className="inline-flex items-center gap-2 rounded-xl bg-rose-500 px-4 py-2 text-xs font-semibold text-white transition hover:bg-rose-400 disabled:opacity-50"
          >
            {savingProfile ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Check className="h-3.5 w-3.5" />}
            <span>{isKa ? 'გემოვნების შენახვა' : 'Save Taste DNA'}</span>
          </button>
        </div>
      )}
    </div>
  )
}

// ---------- Individual Movie Poster Card ----------

interface MovieCardProps {
  movie: MovieItem
  isKa: boolean
  busy: boolean
  compactLibrary?: boolean
  onLove: () => void
  onWatchlist: () => void
  onWatched: () => void
  onDismiss?: () => void
  onSchedule: () => void
  onDelete?: () => void
}

function MovieCard({
  movie,
  isKa,
  busy,
  compactLibrary,
  onLove,
  onWatchlist,
  onWatched,
  onDismiss,
  onSchedule,
  onDelete,
}: MovieCardProps) {
  return (
    <article className="flex flex-col overflow-hidden rounded-2xl border border-white/[0.09] bg-[#131620] transition hover:border-white/20">
      <div className="flex gap-3.5 p-3.5 sm:p-4">
        {/* Real IMDb Poster */}
        <div className="relative h-36 w-24 shrink-0 overflow-hidden rounded-xl border border-white/10 bg-[#0B0D13]">
          {movie.poster_url ? (
            <img
              src={movie.poster_url}
              alt={movie.title}
              loading="lazy"
              className="h-full w-full object-cover"
            />
          ) : (
            <div className="flex h-full w-full flex-col items-center justify-center bg-gradient-to-br from-rose-500/20 to-violet-500/20 p-2 text-center">
              {movie.media_type === 'series' ? (
                <Tv className="h-6 w-6 text-rose-200/70" />
              ) : (
                <Film className="h-6 w-6 text-rose-200/70" />
              )}
            </div>
          )}
          <span className="absolute top-1.5 left-1.5 rounded-md bg-black/75 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-emerald-300 backdrop-blur-xs">
            {movie.match_score}%
          </span>
        </div>

        {/* Title & Metadata */}
        <div className="min-w-0 flex-1">
          <div className="flex items-start justify-between gap-2">
            <h3 className="line-clamp-2 text-sm font-semibold leading-snug text-[#F4F2EC]">
              {movie.title}
            </h3>
            {movie.imdb_rating && (
              <span className="inline-flex shrink-0 items-center gap-0.5 rounded-md bg-amber-300/15 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-amber-200">
                <Star className="h-2.5 w-2.5 fill-amber-300 text-amber-300" />
                {movie.imdb_rating.toFixed(1)}
              </span>
            )}
          </div>

          <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-0.5 font-mono text-[10px] text-zinc-400">
            <span>{movie.media_type === 'series' ? (isKa ? 'სერიალი' : 'Series') : isKa ? 'ფილმი' : 'Movie'}</span>
            {movie.year && <span>· {movie.year}</span>}
            {movie.runtime_mins && (
              <span className="inline-flex items-center gap-0.5">
                · <Clock className="h-2.5 w-2.5" /> {movie.runtime_mins}m
              </span>
            )}
          </div>

          {movie.genres && movie.genres.length > 0 && (
            <div className="mt-2 flex flex-wrap gap-1">
              {movie.genres.slice(0, 3).map((g) => (
                <span
                  key={g}
                  className="rounded-full border border-white/10 bg-white/[0.04] px-2 py-0.5 text-[10px] text-zinc-300"
                >
                  {g}
                </span>
              ))}
            </div>
          )}

          {movie.director && (
            <p className="mt-1.5 truncate text-[11px] text-zinc-400">
              <span className="text-zinc-500">{isKa ? 'რეჟისორი:' : 'Dir:'}</span> {movie.director}
            </p>
          )}
          {movie.cast && movie.cast.length > 0 && (
            <p className="truncate text-[10px] text-zinc-500">{movie.cast.slice(0, 3).join(', ')}</p>
          )}
        </div>
      </div>

      {/* Overview & Personalized Pitch */}
      {(movie.overview || movie.why_for_you) && (
        <div className="space-y-2 px-3.5 pb-3 sm:px-4">
          {movie.overview && (
            <p className="text-xs leading-relaxed text-zinc-300">{movie.overview}</p>
          )}
          {movie.why_for_you && (
            <div className="rounded-xl border border-rose-400/20 bg-rose-500/[0.06] px-3 py-2 text-[11px] leading-relaxed text-rose-100/90">
              <span className="font-semibold text-rose-200">
                {isKa ? '✨ რატომ შენთვის: ' : '✨ Why for you: '}
              </span>
              {movie.why_for_you}
            </div>
          )}
        </div>
      )}

      {/* Action Links Row: Trailer, Where to Watch, IMDb, Schedule Movie Night */}
      <div className="mt-auto flex flex-wrap items-center gap-1.5 border-t border-white/[0.06] px-3.5 py-2.5 sm:px-4">
        {movie.trailer_url && (
          <a
            href={movie.trailer_url}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1 rounded-lg bg-red-500/15 px-2.5 py-1 text-[11px] font-medium text-red-200 transition hover:bg-red-500/25"
          >
            <Play className="h-3 w-3 fill-red-300" />
            <span>{isKa ? 'ტრეილერი' : 'Trailer'}</span>
          </a>
        )}
        {movie.watch_url && (
          <a
            href={movie.watch_url}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1 rounded-lg border border-white/10 bg-white/[0.04] px-2.5 py-1 text-[11px] text-zinc-200 transition hover:bg-white/[0.1]"
          >
            <ExternalLink className="h-3 w-3" />
            <span>{isKa ? 'სად ვუყურო' : 'Watch'}</span>
          </a>
        )}
        {movie.imdb_url && (
          <a
            href={movie.imdb_url}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1 rounded-lg border border-amber-300/20 bg-amber-300/[0.08] px-2 py-1 font-mono text-[10px] font-semibold text-amber-200 transition hover:bg-amber-300/15"
          >
            IMDb
          </a>
        )}
        <button
          type="button"
          disabled={busy}
          onClick={onSchedule}
          className="ml-auto inline-flex items-center gap-1 rounded-lg border border-sky-400/25 bg-sky-400/10 px-2.5 py-1 text-[11px] font-medium text-sky-200 transition hover:bg-sky-400/20 disabled:opacity-40"
        >
          <CalendarPlus className="h-3 w-3" />
          <span>{movie.calendar_event_id ? (isKa ? 'ჩანიშნულია' : 'Scheduled') : isKa ? 'კინოს საღამო' : 'Movie Night'}</span>
        </button>
      </div>

      {/* Taste-Learning Reaction Bar */}
      <div className="flex items-center justify-between gap-1 border-t border-white/[0.06] bg-[#0F121A] px-3 py-2">
        <div className="flex flex-wrap items-center gap-1">
          <button
            type="button"
            disabled={busy}
            onClick={onLove}
            className={`inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-[11px] font-medium transition disabled:opacity-40 ${
              movie.reaction === 'loved'
                ? 'bg-rose-500/25 text-rose-100 ring-1 ring-rose-400/40'
                : 'text-zinc-300 hover:bg-rose-500/15 hover:text-rose-200'
            }`}
          >
            <Heart className={`h-3.5 w-3.5 ${movie.reaction === 'loved' ? 'fill-rose-400 text-rose-400' : ''}`} />
            <span>{isKa ? 'მიყვარს' : 'Love'}</span>
          </button>

          <button
            type="button"
            disabled={busy}
            onClick={onWatchlist}
            className={`inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-[11px] font-medium transition disabled:opacity-40 ${
              movie.status === 'watchlist'
                ? 'bg-amber-300/20 text-amber-100'
                : 'text-zinc-400 hover:bg-white/[0.07] hover:text-zinc-200'
            }`}
          >
            <Bookmark className="h-3.5 w-3.5" />
            <span>{isKa ? 'სიაში' : 'Watchlist'}</span>
          </button>

          <button
            type="button"
            disabled={busy}
            onClick={onWatched}
            className={`inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-[11px] font-medium transition disabled:opacity-40 ${
              movie.status === 'watched'
                ? 'bg-emerald-400/15 text-emerald-200'
                : 'text-zinc-400 hover:bg-white/[0.07] hover:text-zinc-200'
            }`}
          >
            <Check className="h-3.5 w-3.5" />
            <span>{isKa ? 'ნანახი' : 'Seen'}</span>
          </button>
        </div>

        {onDismiss && !compactLibrary && (
          <button
            type="button"
            disabled={busy}
            onClick={onDismiss}
            title={isKa ? 'არ მაინტერესებს (AI ისწავლის)' : 'Not for me (AI learns)'}
            className="inline-flex items-center gap-1 rounded-lg px-2 py-1 text-[11px] text-zinc-500 transition hover:bg-white/[0.06] hover:text-rose-300 disabled:opacity-40"
          >
            <ThumbsDown className="h-3.5 w-3.5" />
          </button>
        )}

        {onDelete && compactLibrary && (
          <button
            type="button"
            disabled={busy}
            onClick={onDelete}
            className="inline-flex items-center gap-1 rounded-lg px-2 py-1 text-[11px] text-zinc-500 transition hover:bg-rose-500/10 hover:text-rose-300 disabled:opacity-40"
          >
            <Trash2 className="h-3.5 w-3.5" />
          </button>
        )}
      </div>
    </article>
  )
}
