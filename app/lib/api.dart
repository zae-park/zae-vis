import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart' show ValueNotifier, kIsWeb;
import 'package:http/http.dart' as http;

import 'l10n/l10n.dart';
import 'models.dart';

/// Server address. Override at build time with
/// `--dart-define=ZAEVIS_API=http://127.0.0.1:4710`.
const _definedBase = String.fromEnvironment('ZAEVIS_API');
const defaultDesktopBase = 'http://127.0.0.1:4710';

String defaultBaseUrl() {
  if (_definedBase.isNotEmpty) return _definedBase;
  // The web build is served by the worklog server itself, so use the same origin.
  if (kIsWeb && Uri.base.scheme.startsWith('http')) return Uri.base.origin;
  return defaultDesktopBase;
}

class ApiException implements Exception {
  ApiException(this.status, this.message, {this.rail = const [], this.code});
  final int status;
  final String message;

  /// The server's `error` code ("cancelled", "no_agent", "busy" …), when it sent one.
  final String? code;

  /// The agent rail when a question failed after one or more attempts.
  final List<RailStop> rail;

  @override
  String toString() => status == 0 ? message : '$message ($status)';
}

/// Adds the app's screen language to every request, so the server's own messages (errors,
/// hints, progress notes) come back in it (server/src/i18n.ts).
class _LocaleClient extends http.BaseClient {
  _LocaleClient(this._inner);
  final http.Client _inner;

  @override
  Future<http.StreamedResponse> send(http.BaseRequest request) {
    request.headers.putIfAbsent('accept-language', () => l10nNow.localeName.startsWith('ko') ? 'ko' : 'en');
    return _inner.send(request);
  }

  @override
  void close() => _inner.close();
}

/// GET /api/auth: whether this browser must sign in (server remote access) and whether it has.
class AuthStatus {
  const AuthStatus({required this.required, required this.ok});
  factory AuthStatus.fromJson(Json j) => AuthStatus(required: j['required'] == true, ok: j['ok'] != false);
  final bool required;
  final bool ok;
}

class WorklogApi {
  WorklogApi({String? baseUrl, http.Client? client})
      : baseUrl = baseUrl ?? defaultBaseUrl(),
        _client = _LocaleClient(client ?? http.Client());

  String baseUrl;
  final http.Client _client;

  Uri _uri(String path, [Map<String, String>? query]) {
    final base = Uri.parse(baseUrl);
    return base.replace(path: '${base.path.replaceAll(RegExp(r'/$'), '')}/api$path', queryParameters: query);
  }

  Future<Json> _get(String path, [Map<String, String>? query]) async {
    final http.Response res;
    try {
      res = await _client.get(_uri(path, query));
    } catch (_) {
      throw ApiException(0, l10nNow.apiCannotConnect(baseUrl));
    }
    return _decode(res);
  }

  Json _decode(http.Response res) {
    final body = utf8.decode(res.bodyBytes);
    if (res.statusCode >= 400) {
      String? message;
      String? code;
      var rail = const <RailStop>[];
      try {
        final j = jsonDecode(body);
        if (j is Json) {
          message = (j['message'] ?? j['reason']) is String ? (j['message'] ?? j['reason']) as String : null;
          rail = RailStop.list(j['rail']);
          code = j['error'] is String ? j['error'] as String : null;
        }
      } catch (_) {}
      throw ApiException(res.statusCode, message ?? (res.statusCode == 404 ? l10nNow.apiNotFound : l10nNow.apiRequestFailed), rail: rail, code: code);
    }
    final Object? decoded;
    try {
      decoded = jsonDecode(body);
    } on FormatException {
      throw ApiException(res.statusCode, l10nNow.apiBadResponse);
    }
    if (decoded is! Json) throw ApiException(res.statusCode, l10nNow.apiBadResponse);
    return decoded;
  }

  Future<bool> health() async {
    try {
      return (await _get('/health'))['ok'] == true;
    } on ApiException {
      return false;
    }
  }

  Future<List<String>> logMonths() async => _months(await _get('/logs'));
  Future<List<String>> summaryMonths() async => _months(await _get('/summaries'));

  List<String> _months(Json j) =>
      (j['months'] is List ? j['months'] as List : const <Object?>[]).whereType<String>().toList();

  Future<List<LogEntry>> log(String month) async {
    final j = await _get('/logs/${Uri.encodeComponent(month)}');
    final list = j['entries'] is List ? j['entries'] as List : const <Object?>[];
    return list.whereType<Json>().map(LogEntry.fromJson).toList();
  }

  /// Edits one log line, identified by its current text ([raw]). A 409 means the file changed.
  Future<String> updateLog(String month, String raw, {String? text, List<String>? tags, List<String>? projects, String? date}) async =>
      ((await _send('PUT', '/logs/${Uri.encodeComponent(month)}', {
        'raw': raw,
        if (text != null) 'text': text,
        if (tags != null) 'tags': tags,
        if (projects != null) 'projects': projects,
        if (date != null) 'date': date,
      }))['line'] as String?) ??
      raw;

  Future<void> deleteLog(String month, String raw) async {
    await _send('DELETE', '/logs/${Uri.encodeComponent(month)}', {'raw': raw});
  }

  Future<String> summary(String month) async =>
      ((await _get('/summaries/${Uri.encodeComponent(month)}'))['markdown'] as String?) ?? '';

  Future<List<Project>> projects() async {
    final j = await _get('/projects');
    final list = j['projects'] is List ? j['projects'] as List : const <Object?>[];
    return list.whereType<Json>().map(Project.fromJson).toList();
  }

  Future<Project> project(String slug) async =>
      Project.fromJson(await _get('/projects/${Uri.encodeComponent(slug)}'));

  Future<SearchResult> search(String query, {int topK = 10}) async =>
      SearchResult.fromJson(await _get('/search', {'q': query, 'topK': '$topK'}));

  Future<IndexStatus> indexStatus() async => IndexStatus.fromJson(await _get('/index'));

  // ── 질문 (answer from the top passages) ───────────────────────────────────
  Future<AskStatus> askStatus() async => AskStatus.fromJson(await _get('/ask'));

  /// Searches, then has the chosen agent answer from the passages. Takes tens of seconds; the server
  /// answers 409 (no agent / busy), 404 (no hits) or 502 (agent failed) as an [ApiException].
  /// Asks; with [conversationId] the question continues that conversation (the server keeps the turns).
  /// One chat line. [shown] is what the chat showed last with its numbers ("[2] 받을래"); [force] skips the router
  /// (the reply to a question back, "답 받기", a retry).
  Future<AskResult> ask(String question, {int topK = 10, String? conversationId, List<({int n, String path})> shown = const [], bool force = false}) async {
    final r = AskResult.fromJson(await _send('POST', '/ask', {
      'q': question,
      'topK': topK,
      if (conversationId != null) 'conversationId': conversationId,
      if (shown.isNotEmpty) 'shown': [for (final s in shown) {'n': s.n, 'path': s.path}],
      if (force) 'force': 'answer',
    }));
    if (r.route == 'digest') digestStarted.value++; // "오늘 거 정리해줘" started one
    return r;
  }

  /// Stops the question in flight; its POST /ask then fails with code `cancelled`. False when none was running.
  Future<bool> cancelAsk() async => (await _send('POST', '/ask/cancel'))['cancelled'] == true;

  Future<Conversation> conversation(String id) async => Conversation.fromJson(await _get('/ask/${Uri.encodeComponent(id)}'));

  Future<void> deleteConversation(String id) async {
    await _send('DELETE', '/ask/${Uri.encodeComponent(id)}');
  }

  /// Collected day files and inbox/processed material, newest first.
  Future<List<OriginFile>> origins({int limit = 400}) async {
    final j = await _get('/origins', {'limit': '$limit'});
    return (j['files'] is List ? j['files'] as List : const <Object?>[]).whereType<Json>().map(OriginFile.fromJson).toList();
  }

  /// The files a log line's "(src: …)" marker points at (empty when none exist any more).
  Future<List<String>> origin(String src) async {
    final j = await _get('/origin', {'src': src});
    return (j['paths'] is List ? j['paths'] as List : const <Object?>[]).whereType<String>().toList();
  }

  /// A markdown file inside the worklog (the original behind a search hit).
  Future<WorklogFile> file(String path) async => WorklogFile.fromJson(await _get('/file', {'path': path}));

  /// Names speakers in a transcript ("A" → "재박"); returns the labels now in the file.
  Future<List<String>> renameSpeakers(String path, Map<String, String> names) async {
    final j = await _send('PUT', '/transcripts/speakers', {'path': path, 'names': names});
    return (j['speakers'] is List ? j['speakers'] as List : const <Object?>[]).whereType<String>().toList();
  }

  /// Queues a speaker pass for a transcript saved without speakers (the kept recording is recognized again).
  /// Progress is the `kind: speakers` job in [inbox] whose file is the transcript's name.
  Future<void> relabelSpeakers(String path) => _send('POST', '/transcripts/relabel', {'path': path});

  /// Where the file itself is served as an attachment (the web build links to it).
  Uri downloadUri(String path) => _uri('/download', {'path': path});

  /// The file's bytes exactly as stored, for saving on the desktop.
  Future<List<int>> downloadBytes(String path) async {
    final http.Response res;
    try {
      res = await _client.get(downloadUri(path));
    } catch (_) {
      throw ApiException(0, l10nNow.apiCannotConnect(baseUrl));
    }
    if (res.statusCode >= 400) _decode(res); // throws with the server's message
    return res.bodyBytes;
  }

  static const _mutating = {'content-type': 'application/json', 'x-zaevis': '1'};

  Future<Json> _send(String method, String path, [Object? body, Map<String, String>? query]) async {
    final http.Response res;
    try {
      final req = http.Request(method, _uri(path, query))
        ..headers.addAll(_mutating)
        ..body = jsonEncode(body ?? const <String, dynamic>{});
      res = await http.Response.fromStream(await _client.send(req));
    } catch (_) {
      throw ApiException(0, l10nNow.apiCannotConnect(baseUrl));
    }
    return _decode(res);
  }

  Future<void> refreshIndex({bool force = false}) async {
    await _send('POST', '/index', {'force': force});
  }

  // ── input (real time) ────────────────────────────────────────────────────
  Future<String> addLog(String text, {List<String> tags = const [], List<String> projects = const []}) async =>
      ((await _send('POST', '/logs', {'text': text, 'tags': tags, 'projects': projects}))['line'] as String?) ?? '';

  Future<Inbox> inbox() async => Inbox.fromJson(await _get('/inbox'));

  Future<String> pasteTranscript(String name, String text) async =>
      ((await _send('POST', '/inbox/transcripts', {'name': name, 'text': text}))['file'] as String?) ?? name;

  /// Uploads a recording; the server queues it for whisperX. Pass [bytes] (web) or [stream] (desktop).
  Future<String> uploadAudio({required String name, required int size, List<int>? bytes, Stream<List<int>>? stream}) async {
    final req = http.StreamedRequest('POST', _uri('/inbox/audio', {'name': name}))
      ..headers['x-zaevis'] = '1'
      ..headers['content-type'] = 'application/octet-stream'
      ..contentLength = size;
    final http.Response res;
    try {
      final sending = _client.send(req);
      unawaited(sending.then((_) {}, onError: (Object _) {})); // errors are surfaced by the await below
      if (bytes != null) {
        req.sink.add(bytes);
      } else if (stream != null) {
        await req.sink.addStream(stream);
      }
      unawaited(req.sink.close()); // completes only once the body is read; don't block on it
      res = await http.Response.fromStream(await sending);
    } catch (_) {
      throw ApiException(0, l10nNow.apiUploadFailed(baseUrl));
    }
    return (_decode(res)['file'] as String?) ?? name;
  }

  /// Speech said into the chat → its text (POST /voice). The server reads it from a temporary file and keeps nothing.
  Future<String> voiceToText(List<int> wav) async {
    final http.Response res;
    try {
      res = await _client.post(_uri('/voice', {'name': 'voice.wav'}), headers: const {'x-zaevis': '1', 'content-type': 'audio/wav'}, body: wav);
    } catch (_) {
      throw ApiException(0, l10nNow.apiVoiceFailed(baseUrl));
    }
    return (_decode(res)['text'] as String?)?.trim() ?? '';
  }

  /// Starts a streaming ASR session (`docs/asr.md`). Throws [ApiException] when whisperX is missing (409).
  Future<({String id, String mode})> asrStart({required String mode, String? language, String? name}) async {
    final body = <String, Object?>{
      'mode': mode,
      if (language != null && language.isNotEmpty) 'language': language,
      if (name != null && name.isNotEmpty) 'name': name,
    };
    final j = await _send('POST', '/asr', body);
    final id = j['id'];
    if (id is! String || id.isEmpty) throw ApiException(502, l10nNow.apiBadResponse);
    return (id: id, mode: (j['mode'] as String?) ?? mode);
  }

  Future<AsrPushResult> asrPush(String id, List<int> pcm) async {
    final http.Response res;
    try {
      res = await _client.post(
        _uri('/asr/${Uri.encodeComponent(id)}/audio'),
        headers: const {'x-zaevis': '1', 'content-type': 'application/octet-stream'},
        body: pcm,
      );
    } catch (_) {
      throw ApiException(0, l10nNow.apiVoiceFailed(baseUrl));
    }
    final j = _decode(res);
    return AsrPushResult.fromJson(j);
  }

  Future<AsrPushResult> asrStop(String id) async {
    final j = await _send('POST', '/asr/${Uri.encodeComponent(id)}/stop', const {});
    return AsrPushResult.fromJson(j);
  }

  Future<void> asrCancel(String id) async {
    try {
      await _send('DELETE', '/asr/${Uri.encodeComponent(id)}', const {});
    } catch (_) {}
  }

  /// Stops a queued or running transcription. The recording stays in the inbox.
  Future<void> cancelTranscription(String file) async {
    await _send('DELETE', '/inbox/audio', const {}, {'name': file});
  }

  // ── data sources (batch) ─────────────────────────────────────────────────
  Future<SourcesState> sources() async => SourcesState.fromJson(await _get('/sources'));

  Future<void> setSourceEnabled(String name, bool enabled) async {
    await _send('PUT', '/sources/${Uri.encodeComponent(name)}', {'enabled': enabled});
  }

  Future<void> saveSourceSettings(String name, Map<String, Object?> settings) async {
    await _send('PUT', '/sources/${Uri.encodeComponent(name)}', {'settings': settings});
  }

  Future<void> addSource(String name, String command, {String? description}) async {
    await _send('POST', '/sources', {'name': name, 'command': command, if (description != null) 'description': description});
  }

  Future<void> removeSource(String name) async {
    await _send('DELETE', '/sources/${Uri.encodeComponent(name)}');
  }

  /// Adds `setopt EXTENDED_HISTORY` to the user's zshrc so new terminals record a time per command.
  /// `changed` is false when the option was already on.
  Future<({String file, bool changed})> enableShellTimestamps() async {
    final j = await _send('POST', '/sources/shell-history/enable-timestamps');
    return (file: (j['file'] as String?) ?? '~/.zshrc', changed: j['changed'] == true);
  }

  Future<void> collect({List<String>? only}) async {
    await _send('POST', '/collect', {if (only != null) 'sources': only});
  }

  /// Speaker diarization login. A 404 means this server does not offer it.
  Future<HfStatus?> hfStatus() async {
    try {
      return HfStatus.fromJson(await _get('/hf'));
    } on ApiException catch (e) {
      if (e.status == 404) return null;
      rethrow;
    }
  }

  Future<HfStatus> hfLogin() async => HfStatus.fromJson(await _send('POST', '/hf/login'));

  Future<HfStatus> hfCheck() async => HfStatus.fromJson(await _send('POST', '/hf/check'));

  Future<HfStatus> hfLogout() async => HfStatus.fromJson(await _send('DELETE', '/hf'));

  // ── external AutoRAG datasources (Slack, Obsidian, GitHub …) ─────────────
  /// Templates with their probe (installed? archive?) and connection state. An older server answers
  /// 404, which reads as "none".
  Future<DatasourcesState> datasources() async {
    try {
      return DatasourcesState.fromJson(await _get('/datasources'));
    } on ApiException catch (e) {
      if (e.status == 404) return const DatasourcesState(datasources: [], syncing: false);
      rethrow;
    }
  }

  /// Creates or updates a connection; the server then syncs the external sources. Only env-var
  /// names go in [connector] — the server refuses token values (400 → [ApiException]).
  Future<void> saveDatasource(String name, {bool? enabled, String? description, Map<String, Object?>? connector, String? type, Map<String, String>? secrets}) async {
    await _send('PUT', '/datasources/${Uri.encodeComponent(name)}', {
      if (enabled != null) 'enabled': enabled,
      if (description != null) 'description': description,
      if (connector != null) 'connector': connector,
      if (type != null) 'type': type,
      // token values by env-var name; the server keeps them in secrets.json (0600) and never returns them
      if (secrets != null && secrets.isNotEmpty) 'secrets': secrets,
    });
  }

  Future<void> removeDatasource(String name) async {
    await _send('DELETE', '/datasources/${Uri.encodeComponent(name)}');
  }

  /// Syncs every enabled external connection (AutoRAG has no per-connection refresh). 409 while busy.
  Future<void> syncDatasources(String name) async {
    await _send('POST', '/datasources/${Uri.encodeComponent(name)}/sync', {});
  }

  // ── settings ─────────────────────────────────────────────────────────────
  /// Saves re-ranking settings; an empty [apiKey] removes the stored key. The key is never returned.
  Future<RerankStatus> updateRerank({bool? enabled, String? apiKey, String? model}) async => RerankStatus.fromJson(
        await _send('PUT', '/settings/rerank', {
          if (enabled != null) 'enabled': enabled,
          if (apiKey != null) 'apiKey': apiKey,
          if (model != null) 'model': model,
        }),
      );

  /// Asks the server to check a key with OpenRouter (the stored key when [apiKey] is null).
  Future<KeyCheck> testRerankKey([String? apiKey]) async =>
      KeyCheck.fromJson(await _send('POST', '/settings/rerank/test', {if (apiKey != null) 'apiKey': apiKey}));

  // ── weekly digest ────────────────────────────────────────────────────────
  Future<DigestStatus> digest() async => DigestStatus.fromJson(await _get('/digest'));

  Future<DigestStatus> updateDigest({bool? subscriptionOnly, String? agent, String? model, bool? weekly, bool? daily, bool? review, List<String>? order, List<String>? skip}) async => DigestStatus.fromJson(
        await _send('PUT', '/digest', {
          if (subscriptionOnly != null) 'subscriptionOnly': subscriptionOnly,
          if (agent != null) 'agent': agent,
          if (model != null) 'model': model,
          if (weekly != null) 'weekly': weekly,
          if (daily != null) 'daily': daily,
          if (review != null) 'review': review,
          if (order != null) 'order': order,
          if (skip != null) 'skip': skip,
        }),
      );

  // ── review of a digest run ───────────────────────────────────────────────
  /// Pending/applied/dismissed digest runs, newest first. An older server without the review flow
  /// answers 404, which reads as "none".
  /// Where the material is on its way to knowledge (see KnowledgeStatus).
  Future<KnowledgeStatus> knowledge() async => KnowledgeStatus.fromJson(await _get('/knowledge'));

  Future<List<ProposalSummary>> proposals() async {
    final Json j;
    try {
      j = await _get('/digest/proposals');
    } on ApiException catch (e) {
      if (e.status == 404) return const [];
      rethrow;
    }
    final list = j['proposals'] is List ? j['proposals'] as List : const <Object?>[];
    return list.whereType<Json>().map(ProposalSummary.fromJson).toList();
  }

  Future<Proposal> proposal(String id) async => Proposal.fromJson(await _get('/digest/proposals/${Uri.encodeComponent(id)}'));

  /// Writes the chosen parts of a proposal into the worklog. Null selections mean "everything".
  Future<void> applyProposal(String id, {List<int>? lines, List<String>? projects, bool? summaries, bool? processed}) async {
    await _send('POST', '/digest/proposals/${Uri.encodeComponent(id)}', {
      'action': 'apply',
      if (lines != null) 'lines': lines,
      if (projects != null) 'projects': projects,
      if (summaries != null) 'summaries': summaries,
      if (processed != null) 'processed': processed,
    });
  }

  Future<void> dismissProposal(String id) async {
    await _send('POST', '/digest/proposals/${Uri.encodeComponent(id)}', {'action': 'dismiss'});
  }

  /// Starts a digest run; the server answers 409 (an [ApiException]) when nothing can run.
  /// `daily` (default): collect first, then every day since the last digest → log lines. `weekly`: the project look back.
  Future<void> runDigest({bool weekly = false}) async {
    await _send('POST', '/digest/run', {'scope': weekly ? 'weekly' : 'daily'});
    digestStarted.value++;
  }

  /// Ticks whenever this app starts a digest (a button, the chat): the top progress pill (LaunchGate) watches it.
  final digestStarted = ValueNotifier<int>(0);

  /// Opening the app: collect → index → daily digest on the server (joins one in progress).
  Future<void> startLaunch() async {
    await _send('POST', '/launch', const {});
  }

  /// Where the launch run is; `launch` is null before the app asked for one.
  Future<LaunchStatus> launchStatus() async => LaunchStatus.fromJson(await _get('/launch'));

  // ── reports (daily / weekly / monthly) ──────────────────────────────────
  Future<ReportsStatus> reports() async => ReportsStatus.fromJson(await _get('/reports'));

  Future<Report> report(String kind, String period) async =>
      Report.fromJson(await _get('/reports/${Uri.encodeComponent(kind)}/${Uri.encodeComponent(period)}'));

  /// Partial update: only the given parts change. Days are weekday codes (mon…sun).
  Future<ReportsStatus> updateReportSettings({
    bool? dailyEnabled,
    List<String>? dailyDays,
    bool? weeklyEnabled,
    String? weeklyDay,
    bool? monthlyEnabled,
    int? monthlyDay,
  }) async =>
      ReportsStatus.fromJson(await _send('PUT', '/reports/settings', {
        if (dailyEnabled != null || dailyDays != null)
          'daily': {if (dailyEnabled != null) 'enabled': dailyEnabled, if (dailyDays != null) 'days': dailyDays},
        if (weeklyEnabled != null || weeklyDay != null)
          'weekly': {if (weeklyEnabled != null) 'enabled': weeklyEnabled, if (weeklyDay != null) 'day': weeklyDay},
        if (monthlyEnabled != null || monthlyDay != null)
          'monthly': {if (monthlyEnabled != null) 'enabled': monthlyEnabled, if (monthlyDay != null) 'day': monthlyDay},
      }));

  /// Starts a report run; without [period] the server picks the current one. 409 (busy / no agent)
  /// and 400 arrive as an [ApiException]. Returns the period the server is making.
  Future<String> runReport(String kind, {String? period}) async =>
      _str((await _send('POST', '/reports/run', {'kind': kind, if (period != null) 'period': period}))['period']);

  Future<AppSettings> settings() async => AppSettings.fromJson(await _get('/settings'));

  Future<AuthStatus> authStatus() async => AuthStatus.fromJson(await _get('/auth'));

  /// Signs this browser in with the access token (`zaevis remote token`); the server sets a cookie.
  Future<void> login(String token) async {
    await _send('POST', '/login', {'token': token});
  }

  Future<AppSettings> updateSettings({String? dailyAt, bool? indexOnInject, bool? localEmbedding, bool? notifications, bool? startAtLogin, bool? speakers, String? transcribeSpeed, String? hotkey, List<String>? memoryPaths, Map<String, Object>? appearance, String? language, String? transcribeLanguage}) async =>
      AppSettings.fromJson(
        await _send('PUT', '/settings', {
          if (dailyAt != null) 'dailyAt': dailyAt,
          if (indexOnInject != null) 'indexOnInject': indexOnInject,
          if (localEmbedding != null) 'localEmbedding': localEmbedding,
          if (notifications != null) 'notifications': notifications,
          if (startAtLogin != null) 'startAtLogin': startAtLogin,
          if (speakers != null) 'speakers': speakers,
          if (transcribeSpeed != null) 'transcribeSpeed': transcribeSpeed,
          if (hotkey != null) 'hotkey': hotkey,
          if (memoryPaths != null) 'memoryPaths': memoryPaths,
          if (appearance != null) 'appearance': appearance,
          if (language != null) 'language': language,
          if (transcribeLanguage != null) 'transcribeLanguage': transcribeLanguage,
        }),
      );
}

String _str(Object? v) => v is String ? v : '';
