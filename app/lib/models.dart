// JSON models for the zaevis server API (server/src/app.ts).

import 'l10n/l10n.dart';

typedef Json = Map<String, dynamic>;

String _str(Object? v) => v is String ? v : '';
List<String> _strList(Object? v) =>
    v is List ? v.whereType<String>().toList() : const <String>[];

class LogEntry {
  const LogEntry({
    required this.date,
    required this.projects,
    required this.tags,
    required this.text,
    required this.source,
    required this.byClaude,
    this.raw = '',
  });

  factory LogEntry.fromJson(Json j) => LogEntry(
        date: _str(j['date']),
        projects: _strList(j['projects']),
        tags: _strList(j['tags']),
        text: _str(j['text']),
        source: j['source'] is String ? j['source'] as String : null,
        byClaude: j['author'] == 'claude',
        raw: _str(j['raw']),
      );

  final String date;
  final List<String> projects;
  final List<String> tags;
  final String text;
  final String? source;
  final bool byClaude;

  /// The line exactly as it is in log/YYYY-MM.md; identifies the line when editing or deleting.
  final String raw;
}

class Project {
  const Project({
    required this.slug,
    required this.title,
    required this.status,
    required this.repos,
    required this.currentState,
    this.markdown,
  });

  factory Project.fromJson(Json j) => Project(
        slug: _str(j['slug']),
        title: _str(j['title']),
        status: _str(j['status']),
        repos: _strList(j['repos']),
        currentState: _str(j['currentState']),
        markdown: j['markdown'] is String ? j['markdown'] as String : null,
      );

  final String slug;
  final String title;
  final String status;
  final List<String> repos;
  final String currentState;
  final String? markdown;
}

class SearchHit {
  const SearchHit({
    required this.number,
    required this.title,
    required this.path,
    required this.snippet,
    this.score,
    this.weak = false,
    this.context,
  });

  factory SearchHit.fromJson(Json j) => SearchHit(
        number: (j['number'] as num?)?.toInt() ?? 0,
        title: _str(j['title']),
        path: _str(j['path']),
        snippet: _str(j['snippet']),
        score: (j['score'] as num?)?.toDouble(),
        weak: j['weak'] == true,
        context: j['context'] is Json ? HitContext.fromJson(j['context'] as Json) : null,
      );

  final int number;
  final String title;
  final String path;
  final String snippet;
  final double? score;

  /// Scored far below the top hit: shown dimmed.
  final bool weak;

  /// Where the hit comes from (source, date, section, author) and the query terms it matched.
  final HitContext? context;
}

class HitContext {
  const HitContext({required this.kind, required this.sourceLabel, this.datasource, this.file, this.date, this.section, this.author, this.matched = const []});

  factory HitContext.fromJson(Json j) {
    final datasource = _strOrNull(j['datasource']);
    return HitContext(
      // one filter chip per external source: "external:obsidian", "external:slack" …
      kind: datasource == null ? _str(j['kind']) : 'external:$datasource',
      sourceLabel: _str(j['sourceLabel']),
      datasource: datasource,
      file: _strOrNull(j['file']),
      date: _strOrNull(j['date']),
      section: _strOrNull(j['section']),
      author: _strOrNull(j['author']),
      matched: (j['matched'] is List ? j['matched'] as List : const <Object?>[]).whereType<String>().toList(),
    );
  }

  final String kind; // git | claude-code | shell-history | transcripts | custom | log | project | summary | inbox | external:<id> | other
  final String sourceLabel;

  /// AutoRAG external datasource the hit came from (obsidian, slack …); null for worklog hits.
  final String? datasource;

  /// Absolute path of the original behind an external hit, when it is a local file.
  final String? file;
  final String? date;
  final String? section;
  final String? author;
  final List<String> matched;

  /// "2026-10-26 · git 커밋 · zaevis · 박재"
  List<String> get labels => [if (date != null) date!, sourceLabel, if (section != null) section!, if (author != null) author!];
}

/// One numbered passage the answer was written from (POST /api/ask → sources[]).
class AskSource {
  const AskSource({required this.n, required this.path, required this.label, required this.passage});
  factory AskSource.fromJson(Json j) => AskSource(n: (j['n'] as num?)?.toInt() ?? 0, path: _str(j['path']), label: _str(j['label']), passage: _str(j['passage']));
  final int n;
  final String path;

  /// "2026-10-26 · git 커밋 · zaevis · 박재"
  final String label;
  final String passage;
}

/// An answer with [n] citations into [sources].
/// The agent asking back because the question could mean different things in the records.
class Clarify {
  const Clarify({required this.question, this.options = const []});
  static Clarify? fromJson(Object? j) {
    if (j is! Json || _str(j['question']).isEmpty) return null;
    return Clarify(question: _str(j['question']), options: (j['options'] is List ? j['options'] as List : const <Object?>[]).whereType<String>().toList());
  }

  final String question;
  final List<String> options;
}

class AskResult {
  const AskResult({required this.question, required this.answer, required this.sources, required this.agent, required this.ms, this.conversationId = '', this.turn = 0, this.rail = const [], this.clarify, this.files = const [], this.route, this.routedBy});
  factory AskResult.fromJson(Json j) => AskResult(
        question: _str(j['q']),
        answer: _str(j['answer']),
        sources: (j['sources'] is List ? j['sources'] as List : const <Object?>[]).whereType<Json>().map(AskSource.fromJson).toList(),
        agent: _str(j['agent']),
        ms: (j['ms'] as num?)?.toInt() ?? 0,
        conversationId: _str(j['conversationId']),
        turn: (j['turn'] as num?)?.toInt() ?? 0,
        rail: RailStop.list(j['rail']),
        clarify: Clarify.fromJson(j['clarify']),
        files: (j['files'] is List ? j['files'] as List : const <Object?>[]).whereType<Json>().map(FoundFile.fromJson).toList(),
        route: j['route'] is Map ? _strOrNull((j['route'] as Map)['intent']) : null,
        routedBy: j['route'] is Map ? _strOrNull((j['route'] as Map)['by']) : null,
      );
  final String question;
  final String answer;

  /// Files handed over to save (the line asked for the files themselves).
  final List<FoundFile> files;

  /// What the line wanted: "search" (a lookup, no answer), "answer" or "files" — decided by [routedBy], "jev" or "agent".
  final String? route;
  final String? routedBy;

  /// Set when the agent asked back instead of answering.
  final Clarify? clarify;
  final List<AskSource> sources;
  final String agent; // claude | codex | gemini | openrouter | jev (routed, no agent called)
  final int ms;

  /// The conversation this turn belongs to and its index in it.
  final String conversationId;
  final int turn;

  /// How the answer was produced: quota skips, then the stop that wrote it.
  final List<RailStop> rail;

  /// The "[n]" numbers in the answer that point at an existing source.
  List<int> get cited => RegExp(r'\[(\d+)\]').allMatches(answer).map((m) => int.parse(m.group(1)!)).where((n) => n >= 1 && n <= sources.length).toSet().toList()..sort();
}

/// One row of the conversation list.
class ConversationSummary {
  const ConversationSummary({required this.id, required this.title, required this.updatedAt, required this.turns});
  factory ConversationSummary.fromJson(Json j) => ConversationSummary(
        id: _str(j['id']),
        title: _str(j['title']),
        updatedAt: DateTime.tryParse(_str(j['updatedAt'])),
        turns: (j['turns'] as num?)?.toInt() ?? 0,
      );
  final String id;
  final String title;
  final DateTime? updatedAt;
  final int turns;
}

/// GET /api/ask/:id — a conversation with every question and answer.
class Conversation {
  const Conversation({required this.id, required this.title, required this.turns});
  factory Conversation.fromJson(Json j) => Conversation(
        id: _str(j['id']),
        title: _str(j['title']),
        turns: (j['turns'] is List ? j['turns'] as List : const <Object?>[]).whereType<Json>().map(AskResult.fromJson).toList(),
      );
  final String id;
  final String title;
  final List<AskResult> turns;
}

/// GET /api/ask: which agent would answer (same choice as the weekly digest), the last answer and the conversations.
class AskStatus {
  const AskStatus({required this.agents, this.chosen, this.last, this.runningQuestion, this.conversations = const [], this.rail = const [], this.runningRail = const []});
  factory AskStatus.fromJson(Json j) {
    final running = j['running'] is Json ? j['running'] as Json : null;
    return AskStatus(
      agents: (j['agents'] is List ? j['agents'] as List : const <Object?>[]).whereType<Json>().map(AgentInfo.fromJson).toList(),
      chosen: _strOrNull(j['chosen']),
      last: j['last'] is Json ? AskResult.fromJson(j['last'] as Json) : null,
      runningQuestion: running == null ? null : _strOrNull(running['q']),
      runningRail: running == null ? const [] : RailStop.list(running['rail']),
      conversations: (j['conversations'] is List ? j['conversations'] as List : const <Object?>[]).whereType<Json>().map(ConversationSummary.fromJson).toList(),
      rail: RailStop.list(j['rail']),
    );
  }
  final List<AgentInfo> agents;
  final String? chosen;
  final AskResult? last;
  final String? runningQuestion;
  final List<ConversationSummary> conversations;

  /// The chain as it stands now: the live attempt while a question runs, otherwise who would be tried.
  final List<RailStop> rail;

  /// Stops reported on the in-flight question, including ones already skipped for quota.
  final List<RailStop> runningRail;

  AgentInfo? get chosenAgent => agents.where((a) => a.id == chosen).firstOrNull;
}

/// One collected or ingested file: the "원본" layer behind the log lines.
class OriginFile {
  const OriginFile({required this.path, required this.source, required this.kind, required this.date, required this.name, required this.bytes});
  factory OriginFile.fromJson(Json j) => OriginFile(
        path: _str(j['path']),
        source: _str(j['source']),
        kind: _str(j['kind']),
        date: _str(j['date']),
        name: _str(j['name']),
        bytes: (j['bytes'] as num?)?.toInt() ?? 0,
      );
  final String path;
  final String source; // git | agent-sessions | shell-history | <connector> | transcripts | session-notes
  final String kind; // source | inbox | processed
  final String date;
  final String name;
  final int bytes;

  String get sourceLabel => switch (source) {
        'git' => l10nNow.modelSourceGit,
        'agent-sessions' => l10nNow.modelSourceAgentSessions,
        'claude-code' => l10nNow.modelSourceClaudeCode,
        'shell-history' => l10nNow.modelSourceShell,
        'transcripts' => l10nNow.modelSourceTranscripts,
        'session-notes' => l10nNow.modelSourceSessionNotes,
        _ => source,
      };
}

class WorklogFile {
  const WorklogFile({required this.path, required this.markdown});
  factory WorklogFile.fromJson(Json j) => WorklogFile(path: _str(j['path']), markdown: _str(j['markdown']));
  final String path;
  final String markdown;
}

/// A worklog file handed over in the chat for saving (`files` of POST /api/ask).
class FoundFile {
  const FoundFile({required this.path, required this.name, required this.bytes, this.date, this.kind = ''});
  factory FoundFile.fromJson(Json j) => FoundFile(
        path: _str(j['path']),
        name: _str(j['name']),
        bytes: (j['bytes'] as num?)?.toInt() ?? 0,
        date: j['date'] is String ? j['date'] as String : null,
        kind: _str(j['kind']),
      );
  final String path;
  final String name;
  final int bytes;
  final String? date;
  final String kind;

  /// "12.4 KB", for the file row.
  String get size => bytes < 1024 ? '$bytes B' : bytes < 1024 * 1024 ? '${(bytes / 1024).toStringAsFixed(1)} KB' : '${(bytes / 1024 / 1024).toStringAsFixed(1)} MB';
}

/// The answer to "which files does this sentence mean": `name` when the request named them (date, kind, file name),
/// `search` when they are the files behind the top search hits, `none` when nothing fit.

class SearchResult {
  const SearchResult({
    required this.ok,
    required this.hits,
    this.errorCode,
    this.errorMessage,
  });

  factory SearchResult.fromJson(Json j) {
    final err = j['error'];
    return SearchResult(
      ok: j['ok'] == true,
      hits: (j['hits'] is List ? j['hits'] as List : const <Object?>[])
          .whereType<Json>()
          .map(SearchHit.fromJson)
          .toList(),
      errorCode: err is Json ? _str(err['code']) : null,
      errorMessage: err is Json ? _str(err['message']) : null,
    );
  }

  final bool ok;
  final List<SearchHit> hits;
  final String? errorCode;
  final String? errorMessage;

  bool get needsRefresh => errorCode == 'index-not-ready';
}

class IndexStatus {
  const IndexStatus({
    required this.refreshing,
    required this.state,
    required this.stale,
    required this.messages,
    this.lastError,
    this.embedding,
    this.progress,
    this.tokenizer,
    this.finishedAt,
  });

  factory IndexStatus.fromJson(Json j) {
    final a = j['autorag'] is Json ? j['autorag'] as Json : const <String, dynamic>{};
    // the Kiwi warning is shown as its own row (with the install button), not as a raw English message
    final diags = (a['diagnostics'] is List ? a['diagnostics'] as List : const <Object?>[]).where((d) => d is! Json || d['code'] != TokenizerStatus.warningCode);
    final last = j['lastRefresh'];
    String? lastError = _str(a['lastError']).isEmpty ? null : _str(a['lastError']);
    if (last is Json && last['ok'] == false) lastError = _str(last['error']);
    return IndexStatus(
      refreshing: j['refreshing'] == true || a['inFlight'] == true,
      state: _str(a['state']),
      stale: a['stale'] == true,
      messages: diags.whereType<Json>().map((d) => _str(d['message'])).where((m) => m.isNotEmpty).toList(),
      lastError: lastError,
      embedding: j['embedding'] is Json ? EmbeddingStatus.fromJson(j['embedding'] as Json) : null,
      progress: a['progress'] is Json ? IndexProgress.fromJson(a['progress'] as Json) : null,
      tokenizer: j['tokenizer'] is Json ? TokenizerStatus.fromJson(j['tokenizer'] as Json) : null,
      finishedAt: last is Json ? DateTime.tryParse(_str(last['finishedAt'])) : null,
    );
  }

  final bool refreshing;
  final String state;
  final bool stale;
  final List<String> messages;
  final String? lastError;

  /// Local embedding daemon for semantic search; null when the server does not manage one.
  final EmbeddingStatus? embedding;

  /// Phase and counts while a refresh runs.
  final IndexProgress? progress;

  /// Korean keyword tokenizer (Kiwi) state; null when the server does not report it.
  final TokenizerStatus? tokenizer;

  /// When the last index refresh finished. Null when this process has not finished one yet.
  final DateTime? finishedAt;
}

/// What the BM25 index tokenizes with — Kiwi morphemes (`multilingual`) or whitespace only — and whether
/// Kiwi is installed. Mirrors `tokenizer` in GET /index and GET /settings.
class TokenizerStatus {
  const TokenizerStatus({required this.active, required this.needsReindex, required this.kiwi});

  /// AutoRAG's diagnostic code when Kiwi is missing.
  static const warningCode = 'lexical-tokenizer-unavailable';

  factory TokenizerStatus.fromJson(Json j) => TokenizerStatus(
        active: _str(j['active']),
        needsReindex: j['needsReindex'] == true,
        kiwi: j['kiwi'] is Json ? KiwiStatus.fromJson(j['kiwi'] as Json) : const KiwiStatus(installed: false),
      );

  /// 'multilingual' (Kiwi morphemes + whole words), 'whitespace', or 'unknown' (no index yet).
  final String active;

  /// Kiwi is here but the index was built without it: rebuild from scratch.
  final bool needsReindex;
  final KiwiStatus kiwi;

  bool get morphemes => active == 'multilingual';

  /// One line for the index sheet and settings.
  String get label => morphemes
      ? l10nNow.modelTokenizerMorphemes
      : kiwi.installed
          ? (needsReindex ? l10nNow.modelTokenizerNeedsReindex : l10nNow.modelTokenizerNextIndex)
          : l10nNow.modelTokenizerSimple;
}

/// The Kiwi library + model as the server found them (`zaevis ext install kiwi` puts them in <상태 폴더>/ext/kiwi).
class KiwiStatus {
  const KiwiStatus({required this.installed, this.library, this.model, this.source, this.version, this.asset, this.downloadMb = 0});

  factory KiwiStatus.fromJson(Json j) => KiwiStatus(
        installed: j['installed'] == true,
        library: _strOrNull(j['library']),
        model: _strOrNull(j['model']),
        source: _strOrNull(j['source']),
        version: _strOrNull(j['version']),
        asset: _strOrNull(j['asset']),
        downloadMb: j['downloadMb'] is num ? (j['downloadMb'] as num).round() : 0,
      );

  final bool installed;
  final String? library;
  final String? model;

  /// 'zaevis' (our install), 'user' (~/.local/kiwi), 'system', 'env' (KIWI_* variables) or null.
  final String? source;
  final String? version;

  /// Release asset for this platform; null means no one-click install here.
  final String? asset;
  final int downloadMb;

  bool get installable => asset != null;
}

/// `minsync serve` (local Qwen3 embedding model) as reported by GET /index.
class EmbeddingStatus {
  const EmbeddingStatus({required this.enabled, required this.state, required this.available, this.model, this.device, this.error});

  factory EmbeddingStatus.fromJson(Json j) => EmbeddingStatus(
        enabled: j['enabled'] == true,
        state: _str(j['state']),
        available: j['available'] != false,
        model: _strOrNull(j['model']),
        device: _strOrNull(j['device']),
        error: _strOrNull(j['error']),
      );

  final bool enabled;
  final String state; // off | starting | ready | failed
  final bool available;
  final String? model;
  final String? device;
  final String? error;

  String get label => switch (state) {
        'ready' => l10nNow.modelEmbeddingReady(model ?? l10nNow.modelEmbeddingLocalModel, device ?? 'cpu'),
        'starting' => l10nNow.modelEmbeddingStarting,
        'failed' => l10nNow.modelEmbeddingFailed(error ?? ''),
        _ => available ? l10nNow.modelEmbeddingOff : l10nNow.modelEmbeddingUnavailable,
      };
}

bool? _boolOrNull(Object? v) => v is bool ? v : null;
String? _strOrNull(Object? v) => v is String && v.isNotEmpty ? v : null;

class SourceOption {
  const SourceOption({required this.key, required this.label, required this.kind, this.help});
  factory SourceOption.fromJson(Json j) =>
      SourceOption(key: _str(j['key']), label: _str(j['label']), kind: _str(j['kind']), help: _strOrNull(j['help']));
  final String key;
  final String label;
  final String kind; // text | path | paths | number | bool
  final String? help;
}

class SourceInfo {
  const SourceInfo({
    required this.name,
    required this.title,
    required this.description,
    required this.builtin,
    required this.enabled,
    required this.settings,
    required this.options,
    this.lastRun,
    this.lastOk,
    this.lastError,
    this.lastNote,
  });

  factory SourceInfo.fromJson(Json j) => SourceInfo(
        name: _str(j['name']),
        title: _str(j['title']),
        description: _str(j['description']),
        builtin: j['builtin'] == true,
        enabled: j['enabled'] != false,
        settings: j['settings'] is Json ? j['settings'] as Json : const <String, dynamic>{},
        options: (j['options'] is List ? j['options'] as List : const <Object?>[])
            .whereType<Json>()
            .map(SourceOption.fromJson)
            .toList(),
        lastRun: _strOrNull(j['lastRun']) == null ? null : DateTime.tryParse(j['lastRun'] as String),
        lastOk: _boolOrNull(j['lastOk']),
        lastError: _strOrNull(j['lastError']),
        lastNote: _strOrNull(j['lastNote']),
      );

  final String name;
  final String title;
  final String description;
  final bool builtin;
  final bool enabled;
  final Json settings;
  final List<SourceOption> options;
  final DateTime? lastRun;
  final bool? lastOk;
  final String? lastError;
  final String? lastNote;

  /// Value of an option as editable text ("paths" become one path per line).
  String optionText(SourceOption o) {
    final v = settings[o.key];
    if (v is List) return v.whereType<String>().join('\n');
    return v == null ? '' : '$v';
  }
}

class CollectStep {
  const CollectStep({required this.name, required this.title, required this.state, this.line, this.fraction, this.note, this.error, this.since});
  factory CollectStep.fromJson(Json j) => CollectStep(
        name: _str(j['name']),
        title: _str(j['title']),
        state: _str(j['state']),
        line: _strOrNull(j['line']),
        fraction: j['fraction'] is num ? (j['fraction'] as num).toDouble() : null,
        note: _strOrNull(j['note']),
        error: _strOrNull(j['error']),
        since: DateTime.tryParse(_str(j['since'])),
      );
  final String name;
  final String title;
  /// waiting | running | done | failed
  final String state;
  final String? line;
  /// 0–1 while whisperX reports a percent for this step.
  final double? fraction;
  final String? note;
  final String? error;
  final DateTime? since;
}

/// Live collect run. [beat] moves while the server is still on this run; [outputAt] moves only when a source prints a line.
class CollectProgress {
  const CollectProgress({required this.startedAt, required this.beat, required this.outputAt, this.currentLine, this.fraction, this.steps = const []});
  factory CollectProgress.fromJson(Json j) {
    final current = j['current'];
    return CollectProgress(
      startedAt: DateTime.tryParse(_str(j['startedAt'])) ?? DateTime.now(),
      beat: DateTime.tryParse(_str(j['beat'])) ?? DateTime.now(),
      outputAt: DateTime.tryParse(_str(j['outputAt'])) ?? DateTime.now(),
      currentLine: current is Json ? _strOrNull(current['line']) : null,
      fraction: current is Json && current['fraction'] is num ? (current['fraction'] as num).toDouble() : null,
      steps: (j['steps'] is List ? j['steps'] as List : const <Object?>[]).whereType<Json>().map(CollectStep.fromJson).toList(),
    );
  }
  final DateTime startedAt;
  final DateTime beat;
  final DateTime outputAt;
  final String? currentLine;
  /// 0–1 for the step running now, when whisperX has reported a percent.
  final double? fraction;
  final List<CollectStep> steps;
}

class SourcesState {
  const SourcesState({required this.sources, required this.collecting, this.progress, this.lastCollectAt, this.lastCollectError});
  factory SourcesState.fromJson(Json j) {
    final last = j['lastCollect'];
    return SourcesState(
      sources: (j['sources'] is List ? j['sources'] as List : const <Object?>[])
          .whereType<Json>()
          .map(SourceInfo.fromJson)
          .toList(),
      collecting: j['collecting'] == true,
      progress: j['progress'] is Json ? CollectProgress.fromJson(j['progress'] as Json) : null,
      lastCollectAt: last is Json ? DateTime.tryParse(_str(last['finishedAt'])) : null,
      lastCollectError: last is Json ? _strOrNull(last['error']) : null,
    );
  }
  final List<SourceInfo> sources;
  final bool collecting;
  final CollectProgress? progress;
  final DateTime? lastCollectAt;
  final String? lastCollectError;
}

/// Hugging Face login for speaker diarization. The token itself never arrives here.
class HfStatus {
  const HfStatus({required this.loggedIn, this.username, this.expiresAt, this.accept = const [], this.loginState, this.userCode, this.verificationUri, this.loginError});
  factory HfStatus.fromJson(Json j) {
    final login = j['login'];
    return HfStatus(
      loggedIn: j['loggedIn'] == true,
      username: _strOrNull(j['username']),
      expiresAt: DateTime.tryParse(_str(j['expiresAt'])),
      accept: j['accept'] is List ? (j['accept'] as List).whereType<String>().toList() : const [],
      loginState: login is Json ? _strOrNull(login['state']) : null,
      userCode: login is Json ? _strOrNull(login['userCode']) : null,
      verificationUri: login is Json ? _strOrNull(login['verificationUri']) : null,
      loginError: login is Json ? _strOrNull(login['error']) : null,
    );
  }
  final bool loggedIn;
  final String? username;
  final DateTime? expiresAt;
  final List<String> accept;
  final String? loginState;
  final String? userCode;
  final String? verificationUri;
  final String? loginError;
}

class InboxFile {
  const InboxFile({required this.name, required this.size, this.modified});
  factory InboxFile.fromJson(Json j) => InboxFile(
        name: _str(j['name']),
        size: (j['size'] as num?)?.toInt() ?? 0,
        modified: DateTime.tryParse(_str(j['modified'])),
      );
  final String name;
  final int size;
  final DateTime? modified;
}

class TranscribeJob {
  const TranscribeJob({required this.file, required this.state, this.kind = 'transcribe', this.result, this.error, this.line, this.fraction});
  factory TranscribeJob.fromJson(Json j) => TranscribeJob(
        file: _str(j['file']),
        kind: _strOrNull(j['kind']) ?? 'transcribe',
        state: _str(j['state']),
        result: _strOrNull(j['result']),
        error: _strOrNull(j['error']),
        line: _strOrNull(j['line']),
        fraction: j['fraction'] is num ? (j['fraction'] as num).toDouble() : null,
      );
  final String file;
  final String state; // queued | running | done | failed | cancelled
  /// "transcribe" (an audio file) or "speakers" (a speaker pass for an existing transcript; [file] is its name).
  final String kind;
  bool get active => state == 'queued' || state == 'running';
  final String? result;
  final String? error;
  /// "음성 인식 45%" while this file is being transcribed.
  final String? line;
  final double? fraction;
}

/// One event from a streaming ASR session (`docs/asr.md`).
class AsrEvent {
  const AsrEvent({required this.type, required this.text, this.at});
  factory AsrEvent.fromJson(Json j) => AsrEvent(type: _str(j['type']), text: _str(j['text']), at: _strOrNull(j['at']));
  final String type; // partial | final
  final String text;
  final String? at;
}

class AsrPushResult {
  const AsrPushResult({required this.events, required this.partial, required this.text, this.draft});
  factory AsrPushResult.fromJson(Json j) => AsrPushResult(
        events: (j['events'] is List ? j['events'] as List : const <Object?>[]).whereType<Json>().map(AsrEvent.fromJson).toList(),
        partial: _str(j['partial']),
        text: _str(j['text']),
        draft: _strOrNull(j['draft']),
      );
  final List<AsrEvent> events;
  final String partial;
  final String text;
  /// Meeting stop only: worklog-relative draft transcript path.
  final String? draft;
}

class Inbox {
  const Inbox({required this.transcripts, required this.sessions, required this.audio, required this.jobs});
  factory Inbox.fromJson(Json j) {
    List<InboxFile> files(String k) =>
        (j[k] is List ? j[k] as List : const <Object?>[]).whereType<Json>().map(InboxFile.fromJson).toList();
    return Inbox(
      transcripts: files('transcripts'),
      sessions: files('sessions'),
      audio: files('audio'),
      jobs: (j['jobs'] is List ? j['jobs'] as List : const <Object?>[])
          .whereType<Json>()
          .map(TranscribeJob.fromJson)
          .toList(),
    );
  }
  final List<InboxFile> transcripts;
  final List<InboxFile> sessions;
  final List<InboxFile> audio;
  final List<TranscribeJob> jobs;

  bool get transcribing => jobs.any((j) => j.state == 'queued' || j.state == 'running');
}

class AppSettings {
  const AppSettings({
    required this.dailyAt,
    required this.indexOnInject,
    required this.worklogDir,
    this.memoryPaths = const [],
    required this.scheduleSupported,
    required this.scheduleInstalled,
    required this.scheduleLoaded,
    required this.whisperx,
    this.localEmbedding = true,
    this.notifications = true,
    this.startAtLogin = false,
    this.startAtLoginSupported = false,
    this.hotkey = '',
    this.rerank,
    this.tokenizer,
    this.scheduleHint,
    this.lastDaily,
    this.speakers,
    this.transcribeSpeed = 'quiet',
    this.theme = 'system',
    this.textScale = 1,
    this.locale = 'system',
    this.language = 'ko',
    this.transcribeLanguage = 'user',
  });

  factory AppSettings.fromJson(Json j) {
    final s = j['schedule'] is Json ? j['schedule'] as Json : const <String, dynamic>{};
    final d = j['lastDaily'];
    return AppSettings(
      dailyAt: _str(j['dailyAt']).isEmpty ? '18:30' : _str(j['dailyAt']),
      indexOnInject: j['indexOnInject'] == true,
      worklogDir: _str(j['worklogDir']),
      memoryPaths: j['memoryPaths'] is List ? (j['memoryPaths'] as List).whereType<String>().toList() : const [],
      scheduleSupported: s['supported'] == true,
      scheduleInstalled: s['installed'] == true,
      scheduleLoaded: s['loaded'] == true,
      scheduleHint: _strOrNull(s['hint']),
      whisperx: j['whisperx'] == true,
      localEmbedding: j['localEmbedding'] != false,
      notifications: j['notifications'] != false,
      startAtLogin: j['startAtLogin'] is Json && (j['startAtLogin'] as Json)['enabled'] == true,
      startAtLoginSupported: j['startAtLogin'] is Json && (j['startAtLogin'] as Json)['supported'] == true,
      hotkey: _str(j['hotkey']),
      rerank: j['rerank'] is Json ? RerankStatus.fromJson(j['rerank'] as Json) : null,
      tokenizer: j['tokenizer'] is Json ? TokenizerStatus.fromJson(j['tokenizer'] as Json) : null,
      lastDaily: d is Json ? DateTime.tryParse(_str(d['lastRun'])) : null,
      speakers: j['speakers'] is Json ? SpeakersStatus.fromJson(j['speakers'] as Json) : null,
      transcribeSpeed: _str(j['transcribeSpeed']) == 'fast' ? 'fast' : 'quiet',
      language: _str(j['language']).isEmpty ? 'ko' : _str(j['language']),
      transcribeLanguage: _str(j['transcribeLanguage']).isEmpty ? 'user' : _str(j['transcribeLanguage']),
      theme: j['appearance'] is Json ? _str((j['appearance'] as Json)['theme']) : 'system',
      textScale: j['appearance'] is Json && (j['appearance'] as Json)['textScale'] is num ? ((j['appearance'] as Json)['textScale'] as num).toDouble() : 1,
      locale: switch (j['appearance'] is Json ? (j['appearance'] as Json)['locale'] : null) { 'ko' => 'ko', 'en' => 'en', _ => 'system' },
    );
  }

  /// Speaker labels on transcripts; null when the server does not report them.
  final SpeakersStatus? speakers;

  /// whisperX CPU use: `quiet` (4 threads, default) or `fast` (every core).
  final String transcribeSpeed;

  /// `appearance`: "system" | "light" | "dark", and the text size factor (see AppPrefs).
  final String theme;
  final double textScale;

  /// The user's own language ("ko"), asked on first run; transcription follows it unless [transcribeLanguage] says
  /// "auto" (whisper detects) or names another code.
  final String language;
  final String transcribeLanguage;

  /// `appearance.locale`: "system" | "ko" | "en".
  final String locale;

  final String dailyAt;
  final bool indexOnInject;
  final bool localEmbedding;
  final bool notifications;

  /// Windows: start the server when the user signs in (server `startAtLogin`); offered only where [startAtLoginSupported].
  final bool startAtLogin;
  final bool startAtLoginSupported;

  /// Global quick-capture hotkey as "meta+shift+space"; empty = platform default.
  final String hotkey;

  /// Optional OpenRouter re-ranking; null when the server does not offer it.
  final RerankStatus? rerank;

  /// Korean morphological tokenizer (Kiwi); null when the server does not report it.
  final TokenizerStatus? tokenizer;
  final String worklogDir;

  /// Folders indexed besides the worklog.
  final List<String> memoryPaths;
  final bool scheduleSupported;
  final bool scheduleInstalled;
  final bool scheduleLoaded;
  final String? scheduleHint;
  final bool whisperx;
  final DateTime? lastDaily;
}

/// Speaker labels: the switch, and the account-free engine's state (server/src/diarize.ts).
class SpeakersStatus {
  const SpeakersStatus({required this.enabled, required this.state, this.error, this.downloadMb = 33, this.hfReady = false});
  factory SpeakersStatus.fromJson(Json j) => SpeakersStatus(
        enabled: j['enabled'] != false,
        state: _str(j['state']),
        error: _strOrNull(j['error']),
        downloadMb: (j['downloadMb'] as num?)?.toInt() ?? 33,
        hfReady: j['hfReady'] == true,
      );
  final bool enabled;

  /// unavailable (no whisperX) · missing · installing · ready · failed
  final String state;
  final String? error;
  final int downloadMb;

  /// A Hugging Face login that accepted the pyannote models: that engine is used instead.
  final bool hfReady;
}

/// Search re-ranking through OpenRouter: the one external model AutoRAG Lite can use. Off by default.
class RerankStatus {
  const RerankStatus({required this.enabled, required this.hasKey, required this.model, required this.external, this.keyHint});

  factory RerankStatus.fromJson(Json j) => RerankStatus(
        enabled: j['enabled'] == true,
        hasKey: j['hasKey'] == true,
        keyHint: _strOrNull(j['keyHint']),
        model: _str(j['model']),
        external: _str(j['external']),
      );

  final bool enabled;
  final bool hasKey;
  final String? keyHint;
  final String model;

  /// What leaves the machine, in plain words ("없음 — …" or "검색어와 상위 25개 문단이 …").
  final String external;

  bool get active => enabled && hasKey;
}

class KeyCheck {
  const KeyCheck({required this.ok, required this.message});
  factory KeyCheck.fromJson(Json j) => KeyCheck(ok: j['ok'] == true, message: _str(j['message']));
  final bool ok;
  final String message;
}

/// An agent the weekly digest can run with: a CLI on this Mac (user's own subscription) or the OpenRouter key.
class AgentInfo {
  const AgentInfo({required this.id, required this.title, required this.available, required this.detail, this.loggedIn, this.loginHint, this.accountOnly = false});
  factory AgentInfo.fromJson(Json j) => AgentInfo(
        id: _str(j['id']),
        title: _str(j['title']),
        available: j['available'] == true,
        detail: _str(j['detail']),
        loggedIn: _boolOrNull(j['loggedIn']),
        loginHint: _strOrNull(j['loginHint']),
        accountOnly: j['accountOnly'] == true,
      );
  final String id; // claude | codex | gemini | openrouter
  final String title;
  final bool available;
  final String detail;

  /// A CLI's sign-in state: false = installed but it would answer "Not logged in"; null = unknown / not a CLI.
  final bool? loggedIn;
  final String? loginHint;
  final bool accountOnly;

  /// Installed, but the server found it signed out — the digest, 질문 and reports skip it until the user logs in.
  bool get needsLogin => available && loggedIn == false;

  /// "로그인 필요: 터미널에서 claude login"
  String get loginNote => l10nNow.modelLoginNeeded(loginHint ?? l10nNow.modelLoginInTerminal);
}

/// One stop on the agent rail: ready, writing, skipped for quota, or the one that wrote.
class RailStop {
  const RailStop({required this.id, required this.title, required this.state, this.metered = false, this.reason});
  factory RailStop.fromJson(Json j) => RailStop(
        id: _str(j['id']),
        title: _str(j['title']),
        state: _str(j['state']).isEmpty ? 'off' : _str(j['state']),
        metered: j['metered'] == true,
        reason: _strOrNull(j['reason']),
      );
  static List<RailStop> list(Object? raw) => raw is List ? raw.whereType<Json>().map(RailStop.fromJson).toList() : const [];

  final String id;
  final String title;

  /// off | login | ready | running | quota | wrote | error
  final String state;
  final bool metered;
  final String? reason;
}

class DigestRun {
  const DigestRun({required this.at, required this.agent, required this.ok, required this.report, this.proposalId, this.rail = const [], this.weekly = true});
  factory DigestRun.fromJson(Json j) => DigestRun(
        at: DateTime.tryParse(_str(j['lastRun'])),
        weekly: j['scope'] != 'daily',
        agent: _str(j['agent']),
        ok: j['ok'] == true,
        report: _str(j['report']),
        proposalId: _strOrNull(j['proposalId']),
        rail: RailStop.list(j['rail']),
      );
  final DateTime? at;
  final String agent;
  final bool ok;
  final String report;

  /// Set when part of the run (project pages, summaries) was held for review.
  final String? proposalId;
  final List<RailStop> rail;

  /// The Monday look back (projects), or a daily run (log lines).
  final bool weekly;
}

/// GET /api/digest: detected agents, the setting, what would run, and the last run.
class DigestStatus {
  const DigestStatus({
    this.subscriptionOnly = false,
    required this.running,
    required this.agent,
    required this.model,
    required this.weekly,
    required this.agents,
    this.daily = true,
    this.review = true,
    this.chosen,
    this.runningAgent,
    this.last,
    this.nextWeekly,
    this.rail = const [],
    this.skip = const [],
    this.startedAt,
    this.runningWeekly = false,
  });

  factory DigestStatus.fromJson(Json j) {
    final s = j['setting'] is Json ? j['setting'] as Json : const <String, dynamic>{};
    return DigestStatus(
      subscriptionOnly: s['subscriptionOnly'] == true,
      running: j['running'] == true,
      runningAgent: _strOrNull(j['agent']),
      agent: _str(s['agent']).isEmpty ? 'auto' : _str(s['agent']),
      model: _str(s['model']),
      weekly: s['weekly'] != false,
      daily: s['daily'] != false,
      review: s['review'] != false,
      agents: (j['agents'] is List ? j['agents'] as List : const <Object?>[]).whereType<Json>().map(AgentInfo.fromJson).toList(),
      skip: s['skip'] is List ? (s['skip'] as List).whereType<String>().toList() : const [],
      chosen: _strOrNull(j['chosen']),
      last: j['last'] is Json ? DigestRun.fromJson(j['last'] as Json) : null,
      nextWeekly: _strOrNull(j['nextWeekly']),
      rail: RailStop.list(j['rail']),
      startedAt: DateTime.tryParse(_str(j['startedAt']))?.toLocal(),
      runningWeekly: j['scope'] == 'weekly',
    );
  }

  final bool subscriptionOnly;
  final bool running;
  final String? runningAgent;

  /// While running: when it started, and whether it is the weekly look back.
  final DateTime? startedAt;
  final bool runningWeekly;
  final String agent; // auto | claude | codex | gemini | openrouter
  final String model;
  final bool weekly;

  /// A daily digest after each collection (log lines, no review).
  final bool daily;
  final List<AgentInfo> agents;

  /// Ids left in the fallback order but not tried.
  final List<String> skip;

  /// The agent "auto" (or the explicit choice) resolves to right now; null when nothing can run.
  final String? chosen;
  final DigestRun? last;
  final String? nextWeekly;

  /// Who would run, or the live attempt while a digest is in progress.
  final List<RailStop> rail;

  /// Review before apply: project pages and summaries wait in a proposal; log lines always go in directly.
  final bool review;
}

/// One row of GET /api/digest/proposals.
class ProposalSummary {
  const ProposalSummary({required this.id, required this.createdAt, required this.agent, required this.status, required this.lines, required this.projects, required this.summaries, required this.processed});
  factory ProposalSummary.fromJson(Json j) => ProposalSummary(
        id: _str(j['id']),
        createdAt: DateTime.tryParse(_str(j['createdAt'])),
        agent: _str(j['agent']),
        status: _str(j['status']),
        lines: (j['lines'] as num?)?.toInt() ?? 0,
        projects: (j['projects'] as num?)?.toInt() ?? 0,
        summaries: (j['summaries'] as num?)?.toInt() ?? 0,
        processed: (j['processed'] as num?)?.toInt() ?? 0,
      );
  final String id;
  final DateTime? createdAt;
  final String agent;
  final String status; // pending | applied | dismissed
  final int lines;
  final int projects;
  final int summaries;
  final int processed;
  bool get pending => status == 'pending';
}

class ProposedLine {
  const ProposedLine({required this.month, required this.line, required this.entry});
  factory ProposedLine.fromJson(Json j) => ProposedLine(
        month: _str(j['month']),
        line: _str(j['line']),
        entry: j['entry'] is Json ? LogEntry.fromJson(j['entry'] as Json) : LogEntry(date: '', projects: const [], tags: const [], text: _str(j['line']), source: null, byClaude: true),
      );
  final String month;
  final String line;
  final LogEntry entry;
}

class ProposedProject {
  const ProposedProject({required this.slug, required this.before, required this.after});
  factory ProposedProject.fromJson(Json j) => ProposedProject(slug: _str(j['slug']), before: j['before'] is String ? j['before'] as String : null, after: _str(j['after']));
  final String slug;
  final String? before;
  final String after;
  bool get isNew => before == null;
}

class ProposedFile {
  const ProposedFile({required this.path, required this.before, required this.after});
  factory ProposedFile.fromJson(Json j) => ProposedFile(path: _str(j['path']), before: j['before'] is String ? j['before'] as String : null, after: _str(j['after']));
  final String path;
  final String? before;
  final String after;
}

/// A digest run's changes, waiting for the user to pick what to keep.
class Proposal {
  const Proposal({
    required this.id,
    required this.createdAt,
    required this.agent,
    required this.report,
    required this.status,
    required this.logLines,
    required this.removedLines,
    required this.projects,
    required this.summaries,
    required this.processed,
  });

  factory Proposal.fromJson(Json j) {
    List<T> list<T>(String k, T Function(Json) f) => (j[k] is List ? j[k] as List : const <Object?>[]).whereType<Json>().map(f).toList();
    return Proposal(
      id: _str(j['id']),
      createdAt: DateTime.tryParse(_str(j['createdAt'])),
      agent: _str(j['agent']),
      report: _str(j['report']),
      status: _str(j['status']),
      logLines: list('logLines', ProposedLine.fromJson),
      removedLines: list('removedLines', ProposedLine.fromJson),
      projects: list('projects', ProposedProject.fromJson),
      summaries: list('summaries', ProposedFile.fromJson),
      processed: list('processed', (m) => (from: _str(m['from']), to: _str(m['to']))),
    );
  }

  final String id;
  final DateTime? createdAt;
  final String agent;
  final String report;
  final String status;
  final List<ProposedLine> logLines;
  final List<ProposedLine> removedLines;
  final List<ProposedProject> projects;
  final List<ProposedFile> summaries;
  final List<({String from, String to})> processed;
  bool get pending => status == 'pending';
}

/// Progress of a running index refresh, from AutoRAG's progress file. Phases run in order:
/// parsed (read every file) → minsync (embed + index) → datasources → jikji → everything → fsearch → finalizing.
class IndexProgress {
  const IndexProgress({required this.phase, this.total, this.scanned, this.written, this.synced});
  factory IndexProgress.fromJson(Json j) {
    final src = j['sourceFiles'] is Json ? j['sourceFiles'] as Json : const <String, dynamic>{};
    final counts = j['parsedCounts'] is Json ? j['parsedCounts'] as Json : const <String, dynamic>{};
    final ms = j['minsync'] is Json ? j['minsync'] as Json : const <String, dynamic>{};
    return IndexProgress(
      phase: _str(j['phase']),
      total: (src['total'] as num?)?.toInt(),
      scanned: (counts['scanned'] as num?)?.toInt(),
      written: (counts['written'] as num?)?.toInt(),
      synced: (ms['synced'] as num?)?.toInt(),
    );
  }
  final String phase;
  final int? total;
  final int? scanned;
  final int? written;
  final int? synced;

  static const _order = ['parsed', 'minsync', 'datasources', 'jikji', 'everything', 'fsearch', 'finalizing'];

  /// Overall 0..1: reading files is the first 60%, embedding the next 30%, the rest the last 10%.
  /// Null (indeterminate) before the first count arrives.
  double? get fraction {
    final i = _order.indexOf(phase);
    if (i < 0) return null;
    if (phase == 'parsed') {
      if (total == null || total! <= 0 || scanned == null) return null;
      return 0.6 * (scanned! / total!).clamp(0, 1);
    }
    if (phase == 'minsync') {
      if (total == null || total! <= 0 || synced == null) return 0.6;
      return 0.6 + 0.3 * (synced! / total!).clamp(0, 1);
    }
    return 0.9 + 0.1 * ((i - 1) / (_order.length - 2)); // datasources … finalizing → 0.92 … 1.0
  }

  /// "본문 읽는 중 12/40 파일"
  String get label {
    final l = l10nNow;
    final files = total != null && scanned != null ? ' ${l.modelProgressFiles(scanned!, total!)}' : '';
    final emb = synced != null ? ' ${l.modelProgressChunks(synced!)}' : '';
    return switch (phase) {
      'parsed' => '${l.modelProgressParsed}$files',
      'minsync' => '${l.modelProgressEmbedding}$emb',
      'datasources' => l.modelProgressDatasources,
      'jikji' => l.modelProgressKeywords,
      'everything' || 'fsearch' => l.modelProgressFileNames,
      'finalizing' => l.modelProgressFinalizing,
      '' => l.modelProgressPreparing,
      _ => phase,
    };
  }
}

// ── external AutoRAG datasources (GET /api/datasources) ──────────────────────

class DatasourceField {
  const DatasourceField({required this.key, required this.label, required this.kind, this.required = false, this.help, this.placeholder, this.defaultValue});
  factory DatasourceField.fromJson(Json j) => DatasourceField(
        key: _str(j['key']),
        label: _str(j['label']),
        kind: _str(j['kind']),
        required: j['required'] == true,
        help: _strOrNull(j['help']),
        placeholder: _strOrNull(j['placeholder']),
        defaultValue: _strOrNull(j['defaultValue']),
      );
  final String key;
  final String label;
  final String kind; // text | path | list | env
  final bool required;
  final String? help;
  final String? placeholder;
  final String? defaultValue;
}

/// What the server knows about one CLI-backed or built-in AutoRAG datasource template (plus its connection, if any).
class ExternalDatasource {
  const ExternalDatasource({
    required this.name,
    required this.template,
    required this.title,
    required this.description,
    required this.fields,
    required this.configured,
    required this.enabled,
    required this.connector,
    this.cliBin,
    this.install,
    this.homepage,
    this.auth,
    this.installKind,
    this.external,
    this.installed,
    this.archive,
    this.env = const [],
    this.unavailable,
    this.note,
    this.autoragStatus,
    this.lastSync,
    this.lastOk,
    this.lastError,
    this.chunks,
  });

  factory ExternalDatasource.fromJson(Json j) {
    final cli = j['cli'] is Json ? j['cli'] as Json : null;
    final probe = j['probe'] is Json ? j['probe'] as Json : const <String, dynamic>{};
    final autorag = j['autorag'] is Json ? j['autorag'] as Json : null;
    final sync = j['sync'] is Json ? j['sync'] as Json : null;
    return ExternalDatasource(
      name: _str(j['name']),
      template: _str(j['template']),
      title: _str(j['title']),
      description: _str(j['description']),
      fields: (j['fields'] is List ? j['fields'] as List : const <Object?>[]).whereType<Json>().map(DatasourceField.fromJson).toList(),
      configured: j['configured'] == true,
      enabled: j['enabled'] == true,
      connector: j['connector'] is Json ? j['connector'] as Json : const <String, dynamic>{},
      cliBin: cli == null ? null : _strOrNull(cli['bin']),
      install: cli == null ? null : _strOrNull(cli['install']),
      homepage: cli == null ? null : _strOrNull(cli['homepage']),
      external: _strOrNull(j['external']),
      installed: _boolOrNull(probe['installed']),
      archive: _boolOrNull(probe['archive']),
      env: (probe['env'] is List ? probe['env'] as List : const <Object?>[])
          .whereType<Json>()
          .map((e) => (name: _str(e['name']), set: e['set'] == true, stored: e['stored'] == true))
          .toList(),
      auth: cli == null ? null : _strOrNull(cli['auth']),
      installKind: cli == null ? null : (cli['npm'] is String ? 'npm' : cli['brew'] is String ? 'brew' : null),
      unavailable: _strOrNull(probe['unavailable']),
      note: _strOrNull(j['note']),
      autoragStatus: autorag == null ? null : _strOrNull(autorag['status']),
      lastSync: sync == null ? null : DateTime.tryParse(_str(sync['lastSync'])),
      lastOk: sync == null ? null : _boolOrNull(sync['ok']),
      lastError: sync == null ? null : _strOrNull(sync['error']),
      chunks: sync == null ? null : (sync['chunks'] is num ? (sync['chunks'] as num).toInt() : null),
    );
  }

  final String name;
  final String template;
  final String title;
  final String description;
  final List<DatasourceField> fields;
  final bool configured;
  final bool enabled;
  final Json connector;
  final String? cliBin;
  final String? install;
  final String? homepage;

  /// What the user still has to do inside the tool (login, token) — zaevis never collects those.
  final String? auth;

  /// "npm" | "brew" when `zaevis ext install <cliBin>` can do the install; null = terminal only.
  final String? installKind;

  /// What leaves the machine, if anything.
  final String? external;

  /// null when the template needs no CLI.
  final bool? installed;
  final bool? archive;
  final List<({String name, bool set, bool stored})> env;
  final String? unavailable;
  final String? note;
  final String? autoragStatus;
  final DateTime? lastSync;
  final bool? lastOk;
  final String? lastError;
  final int? chunks;

  /// Needs a CLI that is not on this machine.
  bool get needsInstall => installed == false;

  /// Value of a connector field as editable text (lists one item per line).
  String fieldText(DatasourceField f) {
    final v = connector[f.key];
    if (v is List) return v.map((e) => '$e').join('\n');
    if (v == null) return f.kind == 'env' ? (f.defaultValue ?? '') : '';
    return '$v';
  }
}

class DatasourcesState {
  const DatasourcesState({required this.datasources, required this.syncing});
  factory DatasourcesState.fromJson(Json j) => DatasourcesState(
        datasources: (j['datasources'] is List ? j['datasources'] as List : const <Object?>[]).whereType<Json>().map(ExternalDatasource.fromJson).toList(),
        syncing: j['syncing'] == true,
      );
  final List<ExternalDatasource> datasources;
  final bool syncing;
}

// ── reports (daily / weekly / monthly) ─────────────────────────────────────

const reportKinds = ['daily', 'weekly', 'monthly'];
const weekdayCodes = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun'];
const weekdayPresets = {
  'weekdays': ['mon', 'tue', 'wed', 'thu', 'fri'],
  'weekend': ['sat', 'sun'],
  'everyday': weekdayCodes,
};

String reportKindLabel(String kind) =>
    switch (kind) { 'daily' => l10nNow.modelKindDaily, 'weekly' => l10nNow.modelKindWeekly, 'monthly' => l10nNow.modelKindMonthly, _ => kind };

/// The kind inside a sentence ("일간" / "daily").
String reportKindWord(String kind) =>
    switch (kind) { 'daily' => l10nNow.modelKindDailyWord, 'weekly' => l10nNow.modelKindWeeklyWord, 'monthly' => l10nNow.modelKindMonthlyWord, _ => kind };

String weekdayLabel(String code) =>
    switch (code) {
      'mon' => l10nNow.modelWeekdayMon,
      'tue' => l10nNow.modelWeekdayTue,
      'wed' => l10nNow.modelWeekdayWed,
      'thu' => l10nNow.modelWeekdayThu,
      'fri' => l10nNow.modelWeekdayFri,
      'sat' => l10nNow.modelWeekdaySat,
      'sun' => l10nNow.modelWeekdaySun,
      _ => code,
    };

/// ISO week (Mon–Sun) of a day: the Thursday of the week decides the year.
({int year, int week}) isoWeekOf(DateTime d) {
  final day = DateTime(d.year, d.month, d.day, 12);
  final thursday = day.add(Duration(days: 3 - (day.weekday - 1)));
  final jan4 = DateTime(thursday.year, 1, 4, 12);
  final week = 1 + ((thursday.difference(jan4).inDays - 3 + (jan4.weekday - 1)) / 7).round();
  return (year: thursday.year, week: week);
}

String _two(int n) => n.toString().padLeft(2, '0');
String dailyPeriod(DateTime d) => '${d.year}-${_two(d.month)}-${_two(d.day)}';
String weeklyPeriod(DateTime d) {
  final w = isoWeekOf(d);
  return '${w.year}-W${_two(w.week)}';
}

String monthlyPeriod(DateTime d) => '${d.year}-${_two(d.month)}';

/// The "지금 만들기" choices: a kind and the period it means on day [now].
class ReportChoice {
  const ReportChoice(this.label, this.kind, this.period);
  final String label;
  final String kind;
  final String period;

  static List<ReportChoice> forNow(DateTime now) {
    final yesterday = now.subtract(const Duration(days: 1));
    final lastWeek = now.subtract(const Duration(days: 7));
    final lastMonth = DateTime(now.year, now.month - 1, 1);
    final l = l10nNow;
    return [
      ReportChoice(l.modelToday, 'daily', dailyPeriod(now)),
      ReportChoice(l.modelYesterday, 'daily', dailyPeriod(yesterday)),
      ReportChoice(l.modelThisWeek, 'weekly', weeklyPeriod(now)),
      ReportChoice(l.modelLastWeek, 'weekly', weeklyPeriod(lastWeek)),
      ReportChoice(l.modelThisMonth, 'monthly', monthlyPeriod(now)),
      ReportChoice(l.modelLastMonth, 'monthly', monthlyPeriod(lastMonth)),
    ];
  }
}

/// One report on disk, as GET /api/reports lists them per kind.
class ReportEntry {
  const ReportEntry({required this.kind, required this.period, required this.path, this.createdAt, this.agent});
  factory ReportEntry.fromJson(Json j) => ReportEntry(
        kind: _str(j['kind']),
        period: _str(j['period']),
        path: _str(j['path']),
        createdAt: DateTime.tryParse(_str(j['createdAt'])),
        agent: _strOrNull(j['agent']),
      );
  final String kind;
  final String period;
  final String path;
  final DateTime? createdAt;

  /// Null for a monthly summary the weekly digest wrote (no front matter).
  final String? agent;
}

/// GET /api/reports/:kind/:period.
class Report {
  const Report({required this.kind, required this.period, required this.path, required this.markdown, this.createdAt, this.agent, this.rangeLabel});
  factory Report.fromJson(Json j) {
    final range = j['range'] is Json ? j['range'] as Json : const <String, dynamic>{};
    return Report(
      kind: _str(j['kind']),
      period: _str(j['period']),
      path: _str(j['path']),
      markdown: _str(j['markdown']),
      createdAt: DateTime.tryParse(_str(j['createdAt'])),
      agent: _strOrNull(j['agent']),
      rangeLabel: _strOrNull(range['label']),
    );
  }
  final String kind;
  final String period;
  final String path;
  final String markdown;
  final DateTime? createdAt;
  final String? agent;
  final String? rangeLabel;
}

/// The last run of one kind (state.json), successful or not.
class ReportRun {
  const ReportRun({required this.kind, required this.period, required this.ok, this.at, this.agent, this.error, this.path, this.rail = const []});
  factory ReportRun.fromJson(Json j) => ReportRun(
        kind: _str(j['kind']),
        period: _str(j['period']),
        ok: j['ok'] == true,
        at: DateTime.tryParse(_str(j['at'])),
        agent: _strOrNull(j['agent']),
        error: _strOrNull(j['error']),
        path: _strOrNull(j['path']),
        rail: RailStop.list(j['rail']),
      );
  final String kind;
  final String period;
  final bool ok;
  final DateTime? at;
  final String? agent;
  final String? error;
  final String? path;
  final List<RailStop> rail;
}

/// config.reports: when the daily job writes which report.
class ReportSettings {
  const ReportSettings({
    this.dailyEnabled = false,
    this.dailyDays = const ['mon', 'tue', 'wed', 'thu', 'fri'],
    this.weeklyEnabled = false,
    this.weeklyDay = 'mon',
    this.monthlyEnabled = true,
    this.monthlyDay = 1,
  });
  factory ReportSettings.fromJson(Json j) {
    final d = j['daily'] is Json ? j['daily'] as Json : const <String, dynamic>{};
    final w = j['weekly'] is Json ? j['weekly'] as Json : const <String, dynamic>{};
    final m = j['monthly'] is Json ? j['monthly'] as Json : const <String, dynamic>{};
    return ReportSettings(
      dailyEnabled: d['enabled'] == true,
      dailyDays: d['days'] is List ? _strList(d['days']) : const ['mon', 'tue', 'wed', 'thu', 'fri'],
      weeklyEnabled: w['enabled'] == true,
      weeklyDay: _str(w['day']).isEmpty ? 'mon' : _str(w['day']),
      monthlyEnabled: m['enabled'] != false,
      monthlyDay: m['day'] is int ? m['day'] as int : 1,
    );
  }
  final bool dailyEnabled;
  final List<String> dailyDays;
  final bool weeklyEnabled;
  final String weeklyDay;
  final bool monthlyEnabled;
  final int monthlyDay;

  /// Which preset the chosen days are, or null for a custom set.
  String? get dailyPreset {
    for (final e in weekdayPresets.entries) {
      if (e.value.length == dailyDays.length && e.value.every(dailyDays.contains)) return e.key;
    }
    return null;
  }
}

/// GET /api/reports.
class ReportsStatus {
  const ReportsStatus({required this.settings, required this.reports, this.running, this.lastRun = const {}, this.defaults = const {}, this.agents = const [], this.chosen, this.rail = const []});
  factory ReportsStatus.fromJson(Json j) {
    final r = j['reports'] is Json ? j['reports'] as Json : const <String, dynamic>{};
    final last = j['lastRun'] is Json ? j['lastRun'] as Json : const <String, dynamic>{};
    final run = j['running'];
    final defaults = j['defaults'] is Json ? j['defaults'] as Json : const <String, dynamic>{};
    return ReportsStatus(
      settings: ReportSettings.fromJson(j['setting'] is Json ? j['setting'] as Json : const <String, dynamic>{}),
      reports: {
        for (final k in reportKinds) k: (r[k] is List ? r[k] as List : const <Object?>[]).whereType<Json>().map(ReportEntry.fromJson).toList(),
      },
      running: run is Json ? ReportRunning(kind: _str(run['kind']), period: _str(run['period']), agent: _strOrNull(run['agent']), rail: RailStop.list(run['rail'])) : null,
      rail: RailStop.list(j['rail']),
      lastRun: {for (final e in last.entries) if (e.value is Json) e.key: ReportRun.fromJson(e.value as Json)},
      defaults: {for (final e in defaults.entries) e.key: _str(e.value)},
      agents: (j['agents'] is List ? j['agents'] as List : const <Object?>[]).whereType<Json>().map(AgentInfo.fromJson).toList(),
      chosen: _strOrNull(j['chosen']),
    );
  }
  final ReportSettings settings;
  final Map<String, List<ReportEntry>> reports;
  final ReportRunning? running;
  final Map<String, ReportRun> lastRun;

  /// The agents the server found (same list as the digest) and which one would write a report now.
  final List<AgentInfo> agents;
  final String? chosen;
  final List<RailStop> rail;
  AgentInfo? get chosenAgent => agents.where((a) => a.id == chosen).firstOrNull;

  /// What a run without a period would make now, per kind.
  final Map<String, String> defaults;

  List<ReportEntry> of(String kind) => reports[kind] ?? const [];
}

class ReportRunning {
  const ReportRunning({required this.kind, required this.period, this.agent, this.rail = const []});
  final String kind;
  final String period;
  final String? agent;
  final List<RailStop> rail;
}

/// "지식화 현황" (GET /api/knowledge): collected → waiting for a digest → waiting for review → knowledge → reports.
class KnowledgeStatus {
  const KnowledgeStatus({
    required this.collectDays,
    this.latestDay,
    this.lastCollect,
    this.collectOk,
    required this.waitingTranscripts,
    required this.waitingSessions,
    required this.waitingSourceDays,
    this.lastDigest,
    this.review = const [],
    required this.logLines,
    this.latestLogDay,
    required this.projects,
    required this.summaries,
    this.dailyReports = false,
    this.weeklyReports = false,
    this.monthlyReports = false,
    this.dailyCount = 0,
    this.weeklyCount = 0,
    this.monthlyCount = 0,
    this.digestRunning = false,
    this.agent,
    this.weekly = true,
    this.daily = true,
    this.nextWeekly,
  });

  factory KnowledgeStatus.fromJson(Json j) {
    Json o(Object? v) => v is Json ? v : const <String, dynamic>{};
    int n(Object? v) => (v as num?)?.toInt() ?? 0;
    final c = o(j['collect']), w = o(j['waiting']), k = o(j['knowledge']), r = o(j['reports']), d = o(j['digest']);
    return KnowledgeStatus(
      collectDays: n(c['days']),
      latestDay: _strOrNull(c['latestDay']),
      lastCollect: DateTime.tryParse(_str(c['lastRun']))?.toLocal(),
      collectOk: c['ok'] is bool ? c['ok'] as bool : null,
      waitingTranscripts: n(w['transcripts']),
      waitingSessions: n(w['sessions']),
      waitingSourceDays: n(w['sourceDays']),
      lastDigest: _strOrNull(w['lastDigest']),
      review: (j['review'] is List ? j['review'] as List : const <Object?>[]).whereType<Json>().map(ProposalSummary.fromJson).toList(),
      logLines: n(k['logLines']),
      latestLogDay: _strOrNull(k['latestLogDay']),
      projects: n(k['projects']),
      summaries: n(k['summaries']),
      dailyReports: o(r['daily'])['enabled'] == true,
      weeklyReports: o(r['weekly'])['enabled'] == true,
      monthlyReports: o(r['monthly'])['enabled'] == true,
      dailyCount: n(o(r['daily'])['count']),
      weeklyCount: n(o(r['weekly'])['count']),
      monthlyCount: n(o(r['monthly'])['count']),
      digestRunning: d['running'] == true,
      agent: _strOrNull(d['agent']),
      weekly: d['weekly'] != false,
      daily: d['daily'] != false,
      nextWeekly: _strOrNull(d['nextWeekly']),
    );
  }

  final int collectDays;
  final String? latestDay;
  final DateTime? lastCollect;
  final bool? collectOk;
  final int waitingTranscripts;
  final int waitingSessions;
  final int waitingSourceDays;
  final String? lastDigest;
  final List<ProposalSummary> review;
  final int logLines;
  final String? latestLogDay;
  final int projects;
  final int summaries;
  final bool dailyReports;
  final bool weeklyReports;
  final bool monthlyReports;
  final int dailyCount;
  final int weeklyCount;
  final int monthlyCount;
  final bool digestRunning;
  final String? agent;
  final bool weekly;

  /// Collected days are turned into log lines every day (digest.daily).
  final bool daily;
  final String? nextWeekly;

  int get waitingFiles => waitingTranscripts + waitingSessions;
  int get reviewLines => review.fold(0, (n, p) => n + p.lines);
  int get reviewProjects => review.fold(0, (n, p) => n + p.projects);
}

/// The one thing to do next, most blocking first.
enum KnowledgeNext { digestRunning, review, collectFailed, nothingCollected, noAgent, digest, reports, allSet }

/// Which step the user is stuck at. A pending review comes first: the work is done and only waits for a click.
KnowledgeNext knowledgeNext(KnowledgeStatus s) {
  if (s.digestRunning) return KnowledgeNext.digestRunning;
  if (s.review.isNotEmpty) return KnowledgeNext.review;
  if (s.collectOk == false) return KnowledgeNext.collectFailed;
  if (s.collectDays == 0 && s.waitingFiles == 0) return KnowledgeNext.nothingCollected;
  // with the daily digest on, two days behind means it is not keeping up (today's is digested in the evening)
  final waiting = s.waitingSourceDays >= (s.daily ? 2 : 3) || s.waitingFiles > 0;
  if (waiting && s.agent == null) return KnowledgeNext.noAgent;
  if (waiting) return KnowledgeNext.digest;
  if (s.logLines > 0 && !s.dailyReports && !s.weeklyReports) return KnowledgeNext.reports;
  return KnowledgeNext.allSet;
}

/// One step of the launch run (server `LaunchStep`): collect, index, digest.
class LaunchStep {
  const LaunchStep({required this.name, required this.state, this.note, this.startedAt, this.finishedAt});
  final String name; // collect | index | digest
  final String state; // pending | running | done | skipped | failed
  final String? note;
  final DateTime? startedAt;
  final DateTime? finishedAt;

  bool get running => state == 'running';
  bool get over => state == 'done' || state == 'skipped' || state == 'failed';

  /// How long it took, or has taken so far.
  Duration? elapsed(DateTime now) {
    final s = startedAt;
    if (s == null) return null;
    return (finishedAt ?? now).difference(s);
  }

  factory LaunchStep.fromJson(Json j) => LaunchStep(
        name: j['name'] as String? ?? '',
        state: j['state'] as String? ?? 'pending',
        note: (j['note'] as String?)?.trim().isEmpty ?? true ? null : (j['note'] as String).trim(),
        startedAt: DateTime.tryParse(j['startedAt'] as String? ?? '')?.toLocal(),
        finishedAt: DateTime.tryParse(j['finishedAt'] as String? ?? '')?.toLocal(),
      );
}

/// GET /api/launch: the collect → index → digest run the app starts when it opens.
class LaunchStatus {
  const LaunchStatus({required this.running, this.steps = const [], this.startedAt, this.finishedAt});
  final bool running;
  final List<LaunchStep> steps;
  final DateTime? startedAt;
  final DateTime? finishedAt;

  /// The step in progress, else the last one that started.
  LaunchStep? get current => steps.where((s) => s.running).firstOrNull ?? steps.where((s) => s.startedAt != null).lastOrNull;

  bool get done => !running && finishedAt != null;

  LaunchStep? step(String name) => steps.where((s) => s.name == name).firstOrNull;

  factory LaunchStatus.fromJson(Json j) {
    final l = j['launch'] is Json ? j['launch'] as Json : null;
    return LaunchStatus(
      running: j['running'] == true,
      steps: [for (final s in (l?['steps'] as List? ?? const [])) if (s is Json) LaunchStep.fromJson(s)],
      startedAt: DateTime.tryParse(l?['startedAt'] as String? ?? '')?.toLocal(),
      finishedAt: DateTime.tryParse(l?['finishedAt'] as String? ?? '')?.toLocal(),
    );
  }
}
