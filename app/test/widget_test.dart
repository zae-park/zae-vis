import 'dart:async';
import 'dart:convert';

import 'package:flutter/gestures.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:zaevis/api.dart';
import 'package:zaevis/backend/backend.dart';
import 'package:zaevis/download.dart';
import 'package:zaevis/l10n/app_localizations.dart';
import 'package:zaevis/main.dart';
import 'package:zaevis/recording/recorder.dart';
import 'package:zaevis/screens/launch_screen.dart';
import 'package:zaevis/screens/onboarding_screen.dart';
import 'package:zaevis/screens/ask_view.dart' show isKnowledgePath;
import 'package:zaevis/screens/file_screen.dart';
import 'package:zaevis/screens/settings_screen.dart';
import 'package:zaevis/screens/search_screen.dart';
import 'package:zaevis/shortcuts.dart';
import 'package:zaevis/app_prefs.dart';
import 'package:zaevis/update.dart';

http.Response _json(Object body, [int status = 200]) => http.Response.bytes(
      utf8.encode(jsonEncode(body)),
      status,
      headers: {'content-type': 'application/json; charset=utf-8'},
    );

final posted = <http.Request>[];
int indexPolls = 0;
String mockHotkey = '';
bool mockObsidianConfigured = false;
String? mockAskAgent = 'claude';
List<Object>? mockAskRail;
List<Object>? mockAskStatusRail;
List<Object>? mockDigestRail;
bool mockKiwiInstalled = false;
bool mockCollecting = false;
bool mockSearchEmpty = false;
List<Object> mockInboxJobs = const [];
bool mockHoldTranscription = false;
String? mockLastAudio;

/// While set, POST /ask waits on it; POST /ask/cancel completes it with 409 cancelled.
Completer<http.Response>? mockAskHold;

/// The first question gets a question back instead of an answer.
bool mockAskClarify = false;

/// whisperX installed, and the speakers block GET /settings reports (null = not reported).
bool mockWhisperx = false;

/// GET /knowledge: by default the pending review the proposal routes below describe.
Map<String, Object?> mockKnowledge = _knowledgeWithReview;
const Map<String, Object?> _knowledgeWithReview = {
  'collect': {'lastRun': '2026-10-27T09:30:00Z', 'ok': true, 'days': 12, 'latestDay': '2026-10-27'},
  'waiting': {'transcripts': 1, 'sessions': 0, 'sourceDays': 5, 'lastDigest': '2026-10-20'},
  'review': [
    {'id': '20261027-100000', 'createdAt': '2026-10-27T01:00:00Z', 'agent': 'claude', 'status': 'pending', 'lines': 2, 'projects': 1, 'summaries': 0, 'processed': 1},
  ],
  'knowledge': {'logLines': 3, 'latestLogDay': '2026-10-09', 'projects': 1, 'summaries': 1},
  'reports': {'daily': {'enabled': false, 'count': 0}, 'weekly': {'enabled': false, 'count': 0}, 'monthly': {'enabled': true, 'count': 1}},
  'digest': {'running': false, 'agent': 'claude', 'weekly': true, 'nextWeekly': '2026-11-09', 'review': true},
};

/// What POST /voice hears (the chat's microphone).
String mockVoiceText = '가장 최근 회의 내용 요약해줘';

/// The transcript GET /file serves for inbox/transcripts paths; PUT /transcripts/speakers renames in it.
String mockTranscript = '# 녹음\n\n(whisperX 자동 전사)\n\n[A] 안녕하세요.\n오늘은 색인 얘기입니다.\n\n[B] 네, 좋아요.\n';
Map<String, Object?>? mockSpeakers;

/// `tokenizer` as GET /settings and GET /index report it (see server/src/kiwi.ts).
Map<String, Object?> _tokenizer() => {
      'active': 'whitespace',
      'needsReindex': mockKiwiInstalled,
      'kiwi': mockKiwiInstalled
          ? {'installed': true, 'library': '/s/ext/kiwi/lib/libkiwi.dylib', 'model': '/s/ext/kiwi/models/cong/base', 'source': 'zaevis', 'version': '0.24.1', 'asset': 'kiwi_mac_arm64_v0.24.1.tgz', 'downloadMb': 129}
          : {'installed': false, 'library': null, 'model': null, 'source': null, 'version': null, 'asset': 'kiwi_mac_arm64_v0.24.1.tgz', 'downloadMb': 129},
    };

/// Picks a section in the settings modal (the home sidebar behind it has its own "검색").
Future<void> _settingsSection(WidgetTester tester, String label) async {
  await tester.tap(find.descendant(of: find.byType(SettingsScreen), matching: find.text(label)).first);
  await tester.pumpAndSettle();
}

/// The settings modal's scrolling content.
Finder _settingsScroll() => find.descendant(of: find.byKey(const ValueKey('settings-content')), matching: find.byType(Scrollable)).first;

/// Records every `zaevis …` the app asks the bundled backend to run.
class _FakeBackend implements Backend {
  _FakeBackend({this.configured = true, this.version, this.installed});
  final bool configured;
  final String? version;
  final DateTime? installed;
  final ran = <List<String>>[];
  List<List<String>> get runs => ran;
  @override
  bool get managed => true;
  @override
  String? get buildVersion => version;
  @override
  DateTime? get installedAt => installed;
  @override
  String? get problem => null;
  @override
  String get home => '/Users/me';
  @override
  bool get isConfigured => configured;
  @override
  Stream<String> run(List<String> args) {
    ran.add(args);
    if (args.join(' ') == 'ext install kiwi') {
      mockKiwiInstalled = true;
      return Stream.fromIterable(['› Kiwi 0.24.1 내려받는 중 (129 MB)', '✓ Kiwi 0.24.1 설치 완료']);
    }
    return Stream.fromIterable(['✓ ${args.first}']);
  }

  @override
  Future<void> ensureServer() async {}
  @override
  Future<void> open(String target) async {}
  @override
  Future<void> installUpdate(String url, void Function(double? progress) onProgress) async {}
}

WorklogApi _fakeApi() => WorklogApi(
      baseUrl: 'http://127.0.0.1:4710',
      client: MockClient((req) async {
        final path = req.url.path;
        // ASR session routes (live chat / meeting draft) — matched before the switch so nested paths work.
        if (path == '/api/asr' && req.method == 'POST') {
          posted.add(req);
          return _json({'id': 'asr-test', 'mode': (jsonDecode(req.body) as Map)['mode'] ?? 'live'}, 201);
        }
        if (path.startsWith('/api/asr/') && req.method == 'POST' && path.endsWith('/audio')) {
          posted.add(req);
          return _json({'events': <Object>[], 'partial': mockVoiceText.isEmpty ? '' : '…', 'text': ''});
        }
        if (path.startsWith('/api/asr/') && req.method == 'POST' && path.endsWith('/stop')) {
          posted.add(req);
          return _json({'events': <Object>[], 'partial': '', 'text': mockVoiceText});
        }
        if (path.startsWith('/api/asr/') && req.method == 'DELETE') {
          posted.add(req);
          return _json({'ok': true});
        }
        switch (path) {
          case '/api/logs' when req.method == 'GET':
            return _json({'months': ['2026-10']});
          case '/api/logs/2026-10' when req.method == 'GET':
            return _json({
              'month': '2026-10',
              'entries': [
                {'date': '10-06', 'projects': ['handbook'], 'tags': ['done'], 'text': '색인을 다시 만듦', 'source': null, 'author': 'me', 'raw': '- 10-06 [[handbook]] #done 색인을 다시 만듦'},
                {'date': '10-08', 'projects': ['notes'], 'tags': ['blocked'], 'text': '색인 누락', 'source': '2026-10-09_회의', 'author': 'claude', 'raw': '- 10-08 [[notes]] #blocked 색인 누락 (src: 2026-10-09_회의)'},
              ],
            });
          case '/api/logs/2026-10' when req.method == 'PUT' || req.method == 'DELETE':
            posted.add(req);
            return _json(req.method == 'PUT' ? {'line': '- 10-08 [[notes]] #done 고친 줄 (src: 2026-10-09_회의)'} : {'ok': true});
          case '/api/search':
            return _json({
              'ok': true,
              'query': req.url.queryParameters['q'],
              'hits': mockSearchEmpty ? <Object>[] : [
                {
                  'number': 1, 'title': '색인 회의', 'path': 'sources/git/2026-10-09.md', 'snippet': '색인할 파일이 빠져서', 'score': 1.0, 'weak': false,
                  'context': {'kind': 'git', 'sourceLabel': 'git 커밋', 'date': '2026-10-09', 'section': 'notes', 'author': '박재', 'matched': ['색인']},
                },
                {'number': 2, 'title': 'x', 'path': 'log/2026-10.md', 'snippet': '무관한 줄', 'score': 0.05, 'weak': true,
                  'context': {'kind': 'log', 'sourceLabel': '한 줄 기록', 'date': '2026-10', 'matched': <Object>[]}},
              ],
            });
          case '/api/ask/20261027-120000' when req.method == 'GET':
            return _json({
              'id': '20261027-120000', 'title': '예전 대화', 'createdAt': '2026-10-27T03:00:00Z', 'updatedAt': '2026-10-27T03:00:00Z',
              'turns': [
                {'q': '예전 질문', 'answer': '예전 답 [1]', 'agent': 'claude', 'ms': 1000, 'conversationId': '20261027-120000', 'turn': 0,
                  'sources': [{'n': 1, 'path': 'log/2026-10.md', 'label': '2026-10 · 한 줄 기록', 'passage': '옛 발췌'}]},
              ],
            });
          case '/api/ask/20261027-120000' when req.method == 'DELETE':
            posted.add(req);
            return _json({'ok': true});
          case '/api/ask' when req.method == 'GET':
            return _json({
              'running': null, 'last': null, 'chosen': mockAskAgent,
              if (mockAskStatusRail != null) 'rail': mockAskStatusRail,
              'conversations': [{'id': '20261027-120000', 'title': '예전 대화', 'updatedAt': '2026-10-27T03:00:00Z', 'turns': 1}],
              'setting': {'agent': 'auto', 'model': ''},
              'agents': [
                {'id': 'claude', 'title': 'Claude Code', 'available': mockAskAgent != null, 'detail': '2.1.304', 'loggedIn': mockAskAgent != null ? true : null},
                {'id': 'codex', 'title': 'Codex CLI', 'available': true, 'detail': 'codex-cli 0.9.0', 'loggedIn': false, 'loginHint': '터미널에서 codex login'},
                {'id': 'openrouter', 'title': 'OpenRouter API', 'available': false, 'detail': '키 없음'},
              ],
            });
          case '/api/ask/cancel' when req.method == 'POST':
            posted.add(req);
            final hold = mockAskHold;
            mockAskHold = null;
            hold?.complete(_json({'error': 'cancelled', 'message': '질문을 멈췄습니다.'}, 409));
            return _json({'cancelled': hold != null});
          case '/api/ask' when req.method == 'POST':
            posted.add(req);
            if (mockAskHold != null) return mockAskHold!.future;
            if (mockAskClarify && (jsonDecode(req.body) as Map)['conversationId'] == null) {
              return _json({
                'q': (jsonDecode(req.body) as Map)['q'], 'agent': 'claude', 'ms': 900, 'conversationId': '20261027-120000', 'turn': 0,
                'answer': '되묻기: 어느 색인을 말씀하시나요?\n- zaevis 검색 색인 [1]\n- rosetta 문서 색인 [2]',
                'clarify': {'question': '어느 색인을 말씀하시나요?', 'options': ['zaevis 검색 색인', 'rosetta 문서 색인']},
                'sources': [
                  {'n': 1, 'path': 'sources/git/2026-10-09.md', 'label': '2026-10-09 · git 커밋', 'passage': '색인할 파일이 빠져서'},
                  {'n': 2, 'path': 'log/2026-10.md', 'label': '2026-10 · 한 줄 기록', 'passage': 'rosetta 색인'},
                ],
              });
            }
            final askBody = jsonDecode(req.body) as Map<String, dynamic>;
            final askQ = askBody['q'] as String;
            // the router's stand-in: a request for a file gets it back, a single word is a lookup (no agent either way)
            if (askBody['force'] != 'answer' && RegExp('받|다운').hasMatch(askQ)) {
              final shownList = (askBody['shown'] as List?)?.cast<Map<String, dynamic>>() ?? const [];
              final cited = RegExp(r'\[(\d+)\]').firstMatch(askQ)?.group(1);
              final path = cited == null ? 'inbox/transcripts/2026-11-02_1703_녹음.txt' : shownList.firstWhere((s) => '${s['n']}' == cited)['path'] as String;
              return _json({
                'q': askQ, 'agent': 'jev', 'ms': 300, 'conversationId': askBody['conversationId'] ?? '20261027-120000', 'turn': 0,
                'answer': '파일:\n- $path', 'sources': <Object>[], 'route': {'by': 'jev', 'intent': 'files'},
                'files': [
                  {'path': path, 'name': path.split('/').last, 'bytes': 2048, 'date': '2026-11-02', 'kind': path.contains('transcripts') ? '전사본' : '한 줄 기록'},
                ],
              });
            }
            if (askBody['force'] != 'answer' && !askQ.trim().contains(' ')) {
              return _json({'q': askQ, 'agent': 'jev', 'ms': 280, 'answer': '', 'sources': <Object>[], 'route': {'by': 'jev', 'intent': 'search'}});
            }
            if (mockAskAgent == null) return _json({'error': 'no_agent', 'message': '답을 쓸 에이전트가 없습니다. Claude Code·Codex·Gemini CLI 중 하나를 설치하세요.'}, 409);
            return _json({
              'q': askBody['q'], 'agent': 'claude', 'ms': 12345,
              'conversationId': askBody['conversationId'] ?? '20261027-120000', 'turn': askBody['conversationId'] == null ? 0 : 1,
              'answer': '색인은 빠뜨린 파일 때문에 막혔다 [1]. 수동으로 채우기로 정했다 [2].',
              if (mockAskRail != null) 'rail': mockAskRail,
              'sources': [
                {'n': 1, 'path': 'sources/git/2026-10-09.md', 'label': '2026-10-09 · git 커밋 · notes · 박재', 'passage': '색인할 파일이 빠져서'},
                {'n': 2, 'path': 'log/2026-10.md', 'label': '2026-10 · 한 줄 기록', 'passage': '색인을 처음부터 다시 만들기로'},
              ],
            });
          case '/api/voice' when req.method == 'POST':
            posted.add(req);
            return _json({'text': mockVoiceText, 'ms': 3100});
          case '/api/transcripts/relabel' when req.method == 'POST':
            posted.add(req);
            final name = ((jsonDecode(req.body) as Map)['path'] as String).split('/').last;
            mockInboxJobs = [
              {'file': name, 'kind': 'speakers', 'state': 'running', 'line': '다시 인식 · 음성 인식 30%', 'fraction': 0.18},
            ];
            return _json({'file': name}, 202);
          case '/api/transcripts/speakers' when req.method == 'PUT':
            posted.add(req);
            final names = ((jsonDecode(req.body) as Map)['names'] as Map).cast<String, String>();
            names.forEach((from, to) => mockTranscript = mockTranscript.replaceAll('[$from] ', '[$to] '));
            return _json({'path': (jsonDecode(req.body) as Map)['path'], 'speakers': ['재박', 'B'], 'markdown': mockTranscript});
          case '/api/file' when (req.url.queryParameters['path'] ?? '').contains('transcripts/'):
            return _json({'path': req.url.queryParameters['path'], 'markdown': mockTranscript});
          case '/api/file':
            return _json({'path': req.url.queryParameters['path'], 'markdown': '# git · 2026-10-09\n\n## notes\n\n- 색인할 파일이 빠져서 — 박재'});
          case '/api/sources' when req.method == 'GET':
            return _json({
              'collecting': mockCollecting,
              if (mockCollecting)
                'progress': {
                  'startedAt': '2026-10-30T05:24:00Z',
                  'beat': DateTime.now().toUtc().toIso8601String(),
                  'outputAt': '2026-10-30T05:24:05Z',
                  'current': {'name': 'transcripts', 'title': '회의 전사본', 'line': '전사 1/1 · 2026-10-30_1424_녹음.wav · 음성 인식 42%', 'fraction': 0.42},
                  'steps': [
                    {'name': 'git', 'title': 'git 커밋', 'state': 'done'},
                    {'name': 'transcripts', 'title': '회의 전사본', 'state': 'running', 'since': '2026-10-30T05:24:10Z', 'line': '전사 1/1 · 2026-10-30_1424_녹음.wav · 음성 인식 42%', 'fraction': 0.42},
                    {'name': 'shell-history', 'title': '셸 명령 이력', 'state': 'waiting'},
                  ],
                },
              'sources': [
                {'name': 'git', 'title': 'git 커밋', 'description': 'd', 'builtin': true, 'enabled': true, 'settings': {'reposRoot': '~/jaepark'}, 'options': [{'key': 'reposRoot', 'label': '저장소 상위 폴더', 'kind': 'path'}], 'lastRun': '2026-10-23T09:00:00Z', 'lastOk': true, 'lastNote': '커밋 3개'},
                {'name': 'shell-history', 'title': '셸 명령 이력', 'description': 'd', 'builtin': true, 'enabled': true, 'settings': {}, 'options': [], 'lastOk': false, 'lastError': 'EXTENDED_HISTORY 필요'},
              ],
            });
          case '/api/inbox':
            return _json({
              'transcripts': [{'name': '2026-10-23_회의.txt', 'size': 2048, 'modified': '2026-10-23T09:00:00Z'}],
              'sessions': <Object>[],
              'audio': <Object>[],
              'jobs': mockHoldTranscription && mockLastAudio != null
                  ? [
                      {'file': mockLastAudio, 'state': 'running', 'line': '음성 인식 10%', 'fraction': 0.1},
                    ]
                  : mockInboxJobs,
            });
          case '/api/settings' when req.method == 'GET':
            return _json({
              'dailyAt': '18:30', 'indexOnInject': false, 'worklogDir': '/w', 'whisperx': mockWhisperx, 'localEmbedding': true, 'hotkey': mockHotkey,
              if (mockSpeakers != null) 'speakers': mockSpeakers, 'transcribeSpeed': 'quiet',
              'schedule': {'supported': true, 'installed': true, 'loaded': true},
              'tokenizer': _tokenizer(),
              'rerank': {'enabled': false, 'hasKey': false, 'keyHint': null, 'model': 'voyageai/rerank-3-lite', 'external': '없음 — 모든 검색은 이 맥 안에서 처리됩니다.'},
            });
          case '/api/digest' when req.method == 'GET':
            return _json({
              'running': false, 'nextWeekly': '2026-11-02', 'chosen': 'claude',
              if (mockDigestRail != null) 'rail': mockDigestRail,
              'setting': {'agent': 'auto', 'model': '', 'weekly': true},
              'agents': [
                {'id': 'claude', 'title': 'Claude Code', 'available': true, 'detail': '2.1.304 (Claude Code)', 'loggedIn': true, 'loginHint': '터미널에서 claude login'},
                {'id': 'codex', 'title': 'Codex CLI', 'available': true, 'detail': 'codex-cli 0.9.0', 'loggedIn': false, 'loginHint': '터미널에서 codex login'},
                {'id': 'gemini', 'title': 'Gemini CLI', 'available': false, 'detail': '설치되지 않음'},
                {'id': 'openrouter', 'title': 'OpenRouter API', 'available': false, 'detail': '키 없음'},
              ],
              'last': {
                'lastRun': '2026-10-26T12:00:00Z', 'agent': 'claude', 'ok': true, 'report': '로그 3줄 추가, inbox 1개 처리',
                if (mockDigestRail != null) 'rail': mockDigestRail,
              },
            });
          case '/api/digest' when req.method == 'PUT':
            posted.add(req);
            return _json({'running': false, 'setting': {'agent': 'auto', 'model': '', 'weekly': true, ...jsonDecode(req.body) as Map}, 'agents': const [], 'chosen': 'claude'});
          case '/api/digest/run':
            posted.add(req);
            return _json({'started': true}, 202);
          case '/api/origins':
            return _json({
              'files': [
                {'path': 'sources/git/2026-10-09.md', 'source': 'git', 'kind': 'source', 'date': '2026-10-09', 'name': '2026-10-09.md', 'bytes': 2048},
                {'path': 'processed/transcripts/2026-10-09_회의.txt', 'source': 'transcripts', 'kind': 'processed', 'date': '2026-10-09', 'name': '2026-10-09_회의.txt', 'bytes': 4096},
                {'path': 'sources/agent-sessions/2026-10-08.md', 'source': 'agent-sessions', 'kind': 'source', 'date': '2026-10-08', 'name': '2026-10-08.md', 'bytes': 1024},
              ],
            });
          case '/api/origin':
            return _json({'src': req.url.queryParameters['src'], 'paths': ['processed/transcripts/2026-10-09_회의.txt']});
          case '/api/projects':
            return _json({'projects': [{'slug': 'notes', 'title': '노트', 'status': '', 'repos': <Object>[], 'currentState': ''}]});
          case '/api/inbox/audio' when req.method == 'DELETE':
            posted.add(req);
            mockHoldTranscription = false;
            mockInboxJobs = const [];
            return _json({'ok': true});
          case '/api/inbox/audio':
            posted.add(req);
            mockLastAudio = req.url.queryParameters['name'];
            return _json({'file': req.url.queryParameters['name']}, 201);
          case '/api/logs' when req.method == 'POST':
            posted.add(req);
            return _json({'month': '2026-10', 'line': '- 10-23 #done x'}, 201);
          case '/api/knowledge':
            return _json(mockKnowledge);
          case '/api/digest/proposals':
            return _json({
              'proposals': [
                {'id': '20261027-100000', 'createdAt': '2026-10-27T01:00:00Z', 'agent': 'claude', 'status': 'pending', 'lines': 2, 'projects': 1, 'summaries': 0, 'processed': 1},
              ],
            });
          case '/api/digest/proposals/20261027-100000' when req.method == 'GET':
            return _json({
              'id': '20261027-100000', 'createdAt': '2026-10-27T01:00:00Z', 'agent': 'claude', 'status': 'pending', 'report': '로그 2줄',
              'logLines': [
                {'month': '2026-10', 'line': '- 10-26 [[notes]] #done 정리 분리 (src: s1)', 'entry': {'date': '10-26', 'projects': ['notes'], 'tags': ['done'], 'text': '정리 분리', 'source': 's1', 'author': 'claude', 'raw': ''}},
                {'month': '2026-10', 'line': '- 10-27 #learned 토큰 상한', 'entry': {'date': '10-27', 'projects': <Object>[], 'tags': ['learned'], 'text': '토큰 상한', 'source': null, 'author': 'claude', 'raw': ''}},
              ],
              'removedLines': <Object>[],
              'projects': [{'slug': 'notes', 'before': '# 노트\n\n옛 상태', 'after': '# 노트\n\n새 상태'}],
              'summaries': <Object>[],
              'processed': [{'from': 'inbox/transcripts/a.txt', 'to': 'processed/transcripts/a.txt'}],
            });
          case '/api/digest/proposals/20261027-100000' when req.method == 'POST':
            posted.add(req);
            return _json({'ok': true, 'applied': {'lines': 1}});
          case '/api/settings' when req.method == 'PUT':
            posted.add(req);
            mockHotkey = (jsonDecode(req.body) as Map<String, dynamic>)['hotkey'] as String? ?? mockHotkey;
            return _json({
              'dailyAt': '18:30', 'indexOnInject': false, 'worklogDir': '/w', 'whisperx': false, 'localEmbedding': true,
              'notifications': false, 'hotkey': 'meta+shift+j',
              'schedule': {'supported': true, 'installed': true, 'loaded': true},
            });
          case '/api/index' when req.method == 'GET':
            indexPolls++;
            return _json(indexPolls == 1
                ? {
                    'refreshing': true,
                    'autorag': {'state': 'indexing', 'inFlight': true, 'stale': true, 'diagnostics': <Object>[],
                      'progress': {'phase': 'parsed', 'sourceFiles': {'total': 40}, 'parsedCounts': {'scanned': 20, 'written': 3, 'deleted': 0, 'skipped': 0}}},
                  }
                : {
                    'refreshing': false, 'lastRefresh': {'ok': true},
                    'autorag': {'state': 'success', 'inFlight': false, 'stale': false, 'diagnostics': [
                      {'code': 'lexical-tokenizer-unavailable', 'severity': 'warning', 'message': 'The "multilingual" BM25 tokenizer needs the Kiwi native library and model, which were not found'},
                    ]},
                    'tokenizer': _tokenizer(),
                  });
          case '/api/index' when req.method == 'POST':
            posted.add(req);
            return _json({'refreshing': true}, 202);
          case '/api/sources' when req.method == 'POST':
            posted.add(req);
            return _json({'ok': true}, 201);
          case '/api/sources/shell-history/enable-timestamps':
            posted.add(req);
            return _json({'ok': true, 'file': '/h/.zshrc', 'changed': true});
          case '/api/hf' when req.method == 'GET':
            return _json({'loggedIn': false, 'accept': <Object>[], 'login': null});
          case '/api/hf/login' when req.method == 'POST':
            posted.add(req);
            return _json({
              'loggedIn': false,
              'accept': <Object>[],
              'login': {'state': 'pending', 'userCode': 'ABCD-EFGH', 'verificationUri': 'https://hf.co/oauth/device'},
            });
          case '/api/collect':
            posted.add(req);
            return _json({'started': true}, 202);
          case '/api/datasources' when req.method == 'GET':
            return _json({
              'syncing': false,
              'datasources': [
                {
                  'name': 'obsidian', 'template': 'obsidian', 'title': 'Obsidian 볼트', 'description': '볼트의 노트를 색인합니다.',
                  'fields': [{'key': 'vaultPath', 'label': '볼트 폴더', 'kind': 'path', 'required': true, 'placeholder': '/Users/me/Vault'}],
                  'cli': null, 'external': '없음', 'probe': {'installed': null, 'binPath': null, 'archive': null, 'env': <Object>[], 'unavailable': null},
                  'configured': mockObsidianConfigured, 'enabled': true, 'note': null, 'connector': mockObsidianConfigured ? {'vaultPath': '/tmp/vault'} : <String, Object>{},
                  'channels': null, 'autorag': mockObsidianConfigured ? {'datasourceId': 'obsidian', 'status': 'active'} : null,
                  'sync': mockObsidianConfigured ? {'lastSync': '2026-10-27T05:48:02Z', 'ok': true, 'chunks': 2} : null,
                },
                {
                  'name': 'slack', 'template': 'slack', 'title': 'Slack', 'description': 'slacrawl 아카이브를 검색합니다.',
                  'fields': [{'key': 'workspace', 'label': '워크스페이스(팀) ID', 'kind': 'text', 'required': true}],
                  'cli': {'bin': 'slacrawl', 'install': 'npm install -g slacrawl', 'homepage': 'https://github.com/openclaw/slacrawl'},
                  'external': null, 'probe': {'installed': false, 'binPath': null, 'archive': false, 'env': <Object>[], 'unavailable': null},
                  'configured': false, 'enabled': false, 'note': null, 'connector': <String, Object>{}, 'channels': null, 'autorag': null, 'sync': null,
                },
                {
                  'name': 'github', 'template': 'github', 'title': 'GitHub 이슈·PR', 'description': 'REST API로 이슈·PR을 가져옵니다.',
                  'fields': [
                    {'key': 'repos', 'label': '저장소', 'kind': 'list', 'required': true},
                    {'key': 'tokenEnv', 'label': '토큰 환경 변수 이름', 'kind': 'env', 'defaultValue': 'GITHUB_TOKEN'},
                  ],
                  'cli': null, 'external': 'api.github.com에 요청', 'probe': {'installed': null, 'binPath': null, 'archive': null, 'env': [{'name': 'GITHUB_TOKEN', 'set': false}], 'unavailable': null},
                  'configured': false, 'enabled': false, 'note': null, 'connector': <String, Object>{}, 'channels': null, 'autorag': null, 'sync': null,
                },
              ],
            });
          case '/api/datasources/obsidian' || '/api/datasources/github' when req.method == 'PUT' || req.method == 'DELETE':
            posted.add(req);
            if (req.method == 'PUT') mockObsidianConfigured = true;
            return _json({'ok': true, 'syncing': true});
          case '/api/datasources/obsidian/sync':
            posted.add(req);
            return _json({'syncing': true}, 202);
          case '/api/launch' when req.method == 'POST':
            posted.add(req);
            return _json({'running': true}, 202);
          case '/api/launch':
            return _json({
              'running': false,
              'launch': {
                'startedAt': '2026-11-04T00:00:00.000Z',
                'finishedAt': '2026-11-04T00:00:05.000Z',
                'steps': [
                  {'name': 'collect', 'state': 'done'},
                  {'name': 'index', 'state': 'done'},
                  {'name': 'digest', 'state': 'skipped', 'note': '3분 전에 정리했습니다.'},
                ],
              },
            });
          default:
            return _json({'error': 'not_found'}, 404);
        }
      }),
    );

/// Emits two PCM chunks. Uses [Stream.fromIterable] so cancel/stop never deadlocks a controller.
class _FakeRecorder implements Recorder {
  bool permission = true;
  bool stopped = false;

  @override
  Future<bool> hasPermission() async => permission;

  @override
  Future<Stream<Uint8List>> startStream({int sampleRate = kSampleRate}) async {
    stopped = false;
    return Stream<Uint8List>.fromIterable([
      Uint8List.fromList([1, 0, 2, 0]),
      Uint8List.fromList([3, 0]),
    ]);
  }

  @override
  Future<void> stop() async {
    stopped = true;
  }

  @override
  Future<void> dispose() async {}
}

void main() {
  test('isKnowledgePath: what the digest and reports write, not what was collected', () {
    for (final p in ['log/2026-10.md', 'projects/crea.md', 'summaries/2026-10.md', 'reports/weekly/2026-W44.md']) {
      expect(isKnowledgePath(p), isTrue, reason: p);
    }
    for (final p in ['sources/git/2026-10-09.md', 'inbox/transcripts/a.txt', 'processed/transcripts/a.txt', '/Users/me/vault/note.md']) {
      expect(isKnowledgePath(p), isFalse, reason: p);
    }
  });

  testWidgets('search shows numbered hits', (tester) async {
    tester.view.physicalSize = const Size(1200, 800);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);

    await tester.pumpWidget(ZaevisApp(desktopIntegration: false, api: _fakeApi()));
    await tester.enterText(find.byType(TextField), '색인');
    await tester.testTextInput.receiveAction(TextInputAction.search);
    await tester.pumpAndSettle();

    expect(find.text('2026-10-09'), findsOneWidget);
    expect(find.text('git 커밋'), findsOneWidget);
    expect(find.text('notes'), findsOneWidget);
    expect(find.text('박재'), findsOneWidget);
    expect(find.text('약한 일치'), findsOneWidget);
    expect(find.text('sources/git/2026-10-09.md'), findsOneWidget);

    await tester.tap(find.text('git 커밋'));
    await tester.pumpAndSettle();
    expect(find.text('2026-10-09.md'), findsOneWidget); // file screen title
    expect(find.textContaining('색인할 파일이 빠져서 — 박재'), findsWidgets);
  });

  testWidgets('a file request comes back as download buttons; "[2] 내려받기" sends what the chat showed', (tester) async {
    tester.view.physicalSize = const Size(1200, 800);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    posted.clear();
    final saved = <String>[];
    final original = Downloads.save;
    Downloads.save = (api, path) async {
      saved.add(path);
      return '/Users/me/Downloads/${path.split('/').last}';
    };
    addTearDown(() => Downloads.save = original);

    await tester.pumpWidget(ZaevisApp(desktopIntegration: false, api: _fakeApi()));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField), '11월 2일 전사본 txt로 다운받아줘');
    await tester.testTextInput.receiveAction(TextInputAction.send);
    await tester.pumpAndSettle();

    expect(jsonDecode(posted.where((r) => r.url.path == '/api/ask').single.body)['q'], '11월 2일 전사본 txt로 다운받아줘');
    expect(find.text('이 파일입니다.'), findsOneWidget);
    expect(find.text('2026-11-02_1703_녹음.txt'), findsOneWidget);
    expect(find.textContaining('전사본 · 2.0 KB'), findsOneWidget);
    await tester.tap(find.text('내려받기'));
    await tester.pumpAndSettle();
    expect(saved, ['inbox/transcripts/2026-11-02_1703_녹음.txt']);
    expect(find.textContaining('저장했습니다: /Users/me/Downloads/2026-11-02_1703_녹음.txt'), findsOneWidget);

    await tester.enterText(find.byType(TextField), '색인은 왜 미뤘지?');
    await tester.testTextInput.receiveAction(TextInputAction.send);
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField), '[2] 내려받기');
    await tester.testTextInput.receiveAction(TextInputAction.send);
    await tester.pumpAndSettle();
    final last = jsonDecode(posted.where((r) => r.url.path == '/api/ask').last.body) as Map;
    expect(last['shown'], [
      {'n': 1, 'path': 'sources/git/2026-10-09.md'},
      {'n': 2, 'path': 'log/2026-10.md'},
    ], reason: 'the answer\'s sources go along, so the server can resolve [2]');
    expect(find.text('2026-10.md'), findsOneWidget);
    await tester.tap(find.text('내려받기').first); // the thread is reversed: the newest turn comes first
    await tester.pumpAndSettle();
    expect(saved.last, 'log/2026-10.md');
  });

  testWidgets('a lookup shows hits; 답 받기 asks the same words past the router; the file screen saves the original', (tester) async {
    tester.view.physicalSize = const Size(1200, 800);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    posted.clear();
    final saved = <String>[];
    final original = Downloads.save;
    Downloads.save = (api, path) async {
      saved.add(path);
      return null; // the user cancelled the dialog
    };
    addTearDown(() => Downloads.save = original);

    await tester.pumpWidget(ZaevisApp(desktopIntegration: false, api: _fakeApi()));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField), '색인');
    await tester.testTextInput.receiveAction(TextInputAction.send);
    await tester.pumpAndSettle();
    expect(find.text('찾은 기록 2건'), findsOneWidget);
    expect(jsonDecode(posted.where((r) => r.url.path == '/api/ask').single.body), {'q': '색인', 'topK': 10}, reason: 'the router took it for a lookup');

    await tester.tap(find.byTooltip('파일 내려받기').first);
    await tester.pumpAndSettle();
    expect(saved, ['sources/git/2026-10-09.md']);
    expect(find.textContaining('저장했습니다'), findsNothing, reason: 'a cancelled dialog says nothing');

    await tester.tap(find.text('git 커밋'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('내려받기'));
    await tester.pumpAndSettle();
    expect(saved.last, 'sources/git/2026-10-09.md');
    await tester.tap(find.byType(BackButton).last);
    await tester.pumpAndSettle();

    await tester.tap(find.text('답 받기'));
    await tester.pumpAndSettle();
    expect(jsonDecode(posted.where((r) => r.url.path == '/api/ask').last.body), {'q': '색인', 'topK': 10, 'force': 'answer'});
    expect(find.textContaining('빠뜨린 파일 때문에 막혔다'), findsOneWidget);
    expect(find.text('답 받기'), findsNothing);
    expect(find.text('찾은 기록 2건 모두 보기'), findsOneWidget, reason: 'the hits shrink to one line under an answer');
  });

  testWidgets('멈추기 stops the answer on the server; 다시 묻기 asks again', (tester) async {
    tester.view.physicalSize = const Size(1200, 800);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    posted.clear();
    mockAskHold = Completer<http.Response>();
    addTearDown(() => mockAskHold = null);

    await tester.pumpWidget(ZaevisApp(desktopIntegration: false, api: _fakeApi()));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField), '색인은 왜 미뤘지?');
    await tester.testTextInput.receiveAction(TextInputAction.send);
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.textContaining('답을 쓰는 중'), findsOneWidget);
    await tester.tap(find.text('멈추기'));
    await tester.pump(const Duration(milliseconds: 300));
    await tester.pump(const Duration(milliseconds: 300));
    expect(posted.where((r) => r.url.path == '/api/ask/cancel'), hasLength(1));
    expect(posted.last.headers['x-zaevis'], '1');
    expect(find.text('멈췄습니다'), findsOneWidget);
    expect(find.textContaining('질문을 멈췄습니다'), findsNothing, reason: 'a stop is not shown as an error');

    await tester.tap(find.text('다시 묻기'));
    await tester.pumpAndSettle();
    expect(posted.where((r) => r.url.path == '/api/ask'), hasLength(2));
    expect(find.text('멈췄습니다'), findsNothing);
    expect(find.textContaining('빠뜨린 파일 때문에 막혔다'), findsOneWidget);
  });

  testWidgets('a question back shows choices; a choice or a typed reply continues as an answer', (tester) async {
    tester.view.physicalSize = const Size(1200, 800);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    posted.clear();
    mockAskClarify = true;
    addTearDown(() => mockAskClarify = false);

    await tester.pumpWidget(ZaevisApp(desktopIntegration: false, api: _fakeApi()));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField), '색인 어떻게 됐어?');
    await tester.testTextInput.receiveAction(TextInputAction.send);
    await tester.pumpAndSettle();
    expect(find.text('되묻기'), findsOneWidget);
    expect(find.text('어느 색인을 말씀하시나요?'), findsOneWidget);
    expect(find.textContaining('되묻기:'), findsNothing, reason: 'the raw marker is not shown');

    await tester.tap(find.widgetWithText(ActionChip, 'rosetta 문서 색인'));
    await tester.pumpAndSettle();
    final asks = posted.where((r) => r.url.path == '/api/ask').toList();
    final reply = jsonDecode(asks.last.body) as Map;
    expect([reply['q'], reply['conversationId'], reply['force']], ['rosetta 문서 색인', '20261027-120000', 'answer'],
        reason: 'after a question back the line is the reply: straight to the agent, past the router');
    expect(find.textContaining('빠뜨린 파일 때문에 막혔다'), findsOneWidget);
    expect(tester.widget<ActionChip>(find.widgetWithText(ActionChip, 'zaevis 검색 색인')).onPressed, isNull, reason: 'an answered question back is closed');
  });

  testWidgets('질문 mode is a conversation: bubbles, a follow-up carries the conversation id, [n] opens the source panel and the file', (tester) async {
    tester.view.physicalSize = const Size(1200, 700);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    posted.clear();

    await tester.pumpWidget(ZaevisApp(desktopIntegration: false, api: _fakeApi()));
    await tester.pumpAndSettle();
    expect(find.text('기록에 말을 거세요'), findsOneWidget);
    expect(find.textContaining('답은 Claude Code가 씁니다'), findsOneWidget);
    expect(find.text('새 대화'), findsWidgets); // header title + button

    await tester.enterText(find.byType(TextField), '색인은 왜 미뤘지?');
    await tester.testTextInput.receiveAction(TextInputAction.send);
    await tester.pumpAndSettle();

    var asks = posted.where((r) => r.url.path == '/api/ask').toList();
    expect(jsonDecode(asks.single.body), {'q': '색인은 왜 미뤘지?', 'topK': 10});
    expect(find.text('색인은 왜 미뤘지?'), findsWidgets); // question bubble (and the header title)
    expect(find.textContaining('빠뜨린 파일 때문에 막혔다'), findsOneWidget);
    expect(find.text('2026-10-09 · git 커밋 · notes · 박재'), findsOneWidget); // source chip
    expect(find.textContaining('Claude Code · 12.3초'), findsOneWidget);
    expect(find.text('근거: 정리된 기록 1 · 원본 1'), findsOneWidget, reason: 'log/ is digested, sources/git is raw');
    expect(find.byType(TextField), findsOneWidget, reason: 'the composer stays at the bottom');

    // hover a [2] mark: the tooltip previews the passage
    final gesture = await tester.createGesture(kind: PointerDeviceKind.mouse);
    await gesture.addPointer(location: Offset.zero);
    addTearDown(gesture.removePointer);
    await gesture.moveTo(tester.getCenter(find.widgetWithText(InkWell, '2').first));
    await tester.pump(const Duration(milliseconds: 800));
    expect(find.textContaining('[2] 2026-10 · 한 줄 기록'), findsOneWidget);
    await gesture.moveTo(Offset.zero);
    await tester.pumpAndSettle();

    // tapping it opens the side panel (wide layout) with the full passage and a way to the file
    await tester.tap(find.widgetWithText(InkWell, '2').first);
    await tester.pumpAndSettle();
    expect(find.text('근거 2 / 2'), findsOneWidget);
    expect(find.text('색인을 처음부터 다시 만들기로'), findsOneWidget);
    await tester.tap(find.byTooltip('이전 근거'));
    await tester.pumpAndSettle();
    expect(find.text('근거 1 / 2'), findsOneWidget);
    await tester.tap(find.text('원문 열기'));
    await tester.pumpAndSettle();
    expect(find.text('2026-10-09.md'), findsOneWidget); // file screen title
    await tester.tap(find.byType(BackButton).last);
    await tester.pumpAndSettle();

    // a follow-up stays in the same conversation
    await tester.enterText(find.byType(TextField), '그건 왜?');
    await tester.testTextInput.receiveAction(TextInputAction.send);
    await tester.pumpAndSettle();
    asks = posted.where((r) => r.url.path == '/api/ask').toList();
    final followUp = jsonDecode(asks.last.body) as Map;
    expect([followUp['q'], followUp['conversationId'], followUp['force']], ['그건 왜?', '20261027-120000', null]);
    expect((followUp['shown'] as List).length, 2, reason: 'the previous answer\'s sources go along');
    expect(find.text('그건 왜?'), findsOneWidget);
    expect(find.textContaining('빠뜨린 파일 때문에 막혔다'), findsNWidgets(2));

    // 새 대화 clears the thread; 이전 대화 brings one back
    await tester.tap(find.byIcon(Icons.add_comment_outlined)); // the 새 대화 button (TextButton.icon is not a TextButton)
    await tester.pumpAndSettle();
    expect(find.text('그건 왜?'), findsNothing);
    await tester.tap(find.byTooltip('이전 대화'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('예전 대화'));
    await tester.pumpAndSettle();
    expect(find.text('예전 질문'), findsWidgets);
    expect(find.textContaining('예전 답'), findsOneWidget);
    await tester.tap(find.byTooltip('이 대화 지우기'));
    await tester.pumpAndSettle();
    expect(posted.last.method, 'DELETE');
    expect(find.text('예전 질문'), findsNothing);
  });

  testWidgets('질문 mode on a narrow window opens the source as a bottom sheet', (tester) async {
    tester.view.physicalSize = const Size(800, 700);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);

    await tester.pumpWidget(ZaevisApp(desktopIntegration: false, api: _fakeApi()));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField), '색인 왜 미뤘어?');
    await tester.testTextInput.receiveAction(TextInputAction.send);
    await tester.pumpAndSettle();
    await tester.tap(find.widgetWithText(InkWell, '1').first);
    await tester.pumpAndSettle();
    expect(find.byType(BottomSheet), findsOneWidget);
    expect(find.text('근거 1 / 2'), findsOneWidget);
    expect(find.text('색인할 파일이 빠져서'), findsOneWidget);
    await tester.tap(find.byTooltip('닫기'));
    await tester.pumpAndSettle();
    expect(find.byType(BottomSheet), findsNothing);
  });

  testWidgets('질문 rail names the quota skip and who wrote', (tester) async {
    tester.view.physicalSize = const Size(1200, 700);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    mockAskStatusRail = [
      {'id': 'claude', 'title': 'Claude Code', 'state': 'ready'},
      {'id': 'codex', 'title': 'Codex CLI', 'state': 'ready'},
      {'id': 'openrouter', 'title': 'OpenRouter API', 'state': 'ready', 'metered': true},
    ];
    mockAskRail = [
      {'id': 'claude', 'title': 'Claude Code', 'state': 'quota', 'reason': 'You have hit your usage limit'},
      {'id': 'codex', 'title': 'Codex CLI', 'state': 'wrote'},
      {'id': 'openrouter', 'title': 'OpenRouter API', 'state': 'ready', 'metered': true},
    ];
    addTearDown(() {
      mockAskRail = null;
      mockAskStatusRail = null;
    });

    await tester.pumpWidget(ZaevisApp(desktopIntegration: false, api: _fakeApi()));
    await tester.pumpAndSettle();
    expect(find.text('서비스 순서'), findsOneWidget);
    expect(find.text('OpenRouter API · 사용량'), findsOneWidget);
    expect(find.text('Claude Code · 할당량'), findsNothing);

    await tester.enterText(find.byType(TextField), '누가 썼지?');
    await tester.testTextInput.receiveAction(TextInputAction.send);
    await tester.pumpAndSettle();
    expect(find.text('Claude Code · 할당량'), findsOneWidget);
    expect(find.text('Codex CLI · 작성'), findsOneWidget);
    expect(find.textContaining('Claude Code 할당량 → Codex CLI가 작성 · 12.3초'), findsOneWidget);
  });

  testWidgets('설정 정리 shows the rail and names a quota skip on the last run', (tester) async {
    tester.view.physicalSize = const Size(1200, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    mockDigestRail = [
      {'id': 'claude', 'title': 'Claude Code', 'state': 'quota', 'reason': 'You have hit your usage limit'},
      {'id': 'codex', 'title': 'Codex CLI', 'state': 'wrote'},
    ];
    addTearDown(() => mockDigestRail = null);

    await tester.pumpWidget(ZaevisApp(desktopIntegration: false, api: _fakeApi()));
    await tester.tap(find.byTooltip('설정'));
    await tester.pumpAndSettle();
    await _settingsSection(tester, '정리');
    await tester.scrollUntilVisible(find.text('지금 정리하기'), 200, scrollable: _settingsScroll());
    expect(find.text('서비스 순서'), findsOneWidget);
    expect(find.text('Claude Code · 할당량'), findsOneWidget);
    expect(find.text('Codex CLI · 작성'), findsOneWidget);
    expect(find.textContaining('Claude Code 할당량으로 건너뜀'), findsOneWidget);
  });

  testWidgets('질문 mode without an agent explains and offers the settings', (tester) async {
    tester.view.physicalSize = const Size(1200, 700);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    mockAskAgent = null;
    addTearDown(() => mockAskAgent = 'claude');

    await tester.pumpWidget(ZaevisApp(desktopIntegration: false, api: _fakeApi()));
    await tester.pumpAndSettle();
    expect(find.textContaining('답을 쓸 에이전트가 없습니다'), findsOneWidget);
    expect(find.text('Codex CLI: 로그인 필요: 터미널에서 codex login'), findsOneWidget);
    expect(find.text('설정 열기'), findsOneWidget);

    await tester.enterText(find.byType(TextField), 'x는 왜?');
    await tester.testTextInput.receiveAction(TextInputAction.send);
    await tester.pumpAndSettle();
    expect(find.textContaining('Claude Code·Codex·Gemini CLI 중 하나를 설치하세요'), findsOneWidget);
    await tester.tap(find.text('설정 열기'));
    await tester.pumpAndSettle();
    expect(find.byType(SettingsScreen), findsOneWidget);
    expect(find.text('에이전트 순서'), findsOneWidget, reason: 'it opens on the section that picks the agent');
  });

  testWidgets('settings 정리: the daily digest switch saves; 주간 정리 runs the weekly scope', (tester) async {
    tester.view.physicalSize = const Size(1300, 1400);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    posted.clear();
    await tester.pumpWidget(MaterialApp(
      home: Builder(builder: (context) => Scaffold(body: Center(child: TextButton(
        onPressed: () => SettingsScreen.show(context, api: _fakeApi(), onServerChanged: () {}, initial: SettingsSection.digest),
        child: const Text('열기'),
      )))),
    ));
    await tester.tap(find.text('열기'));
    await tester.pumpAndSettle();
    final daily = find.widgetWithText(SwitchListTile, '매일 정리');
    expect(daily, findsOneWidget);
    expect(find.textContaining('검토 없이 바로 들어갑니다'), findsOneWidget);
    expect(find.text('프로젝트 갱신은 검토 후 적용'), findsOneWidget);
    // the weekly button first: the toast after it would cover the bottom of the dialog
    final weekly = find.widgetWithText(TextButton, '주간 정리');
    await tester.ensureVisible(weekly);
    await tester.pumpAndSettle();
    await tester.tap(weekly);
    await tester.pumpAndSettle();
    expect(jsonDecode(posted.lastWhere((r) => r.url.path == '/api/digest/run').body), {'scope': 'weekly'});
    await tester.ensureVisible(daily);
    await tester.pumpAndSettle();
    await tester.tap(daily);
    await tester.pumpAndSettle();
    expect(jsonDecode(posted.lastWhere((r) => r.method == 'PUT').body), {'daily': false});
    final account = find.widgetWithText(SwitchListTile, '구독 계정으로 로그인한 CLI만 사용');
    await tester.ensureVisible(account);
    await tester.pumpAndSettle();
    await tester.tap(account);
    await tester.pumpAndSettle();
    expect(jsonDecode(posted.lastWhere((r) => r.method == 'PUT').body), {'subscriptionOnly': true});
  });

  testWidgets('settings is a modal over the app; 일반 shows the version, install date and the update', (tester) async {
    tester.view.physicalSize = const Size(1300, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final installs = <String>[];
    final updates = UpdateController(
      localVersion: '0.1.0+20261103061250',
      install: (url, onProgress) async => installs.add(url),
      fetch: (_) async => UpdateOffer(local: parseBuild('0.1.0+20261103061250')!, remote: parseBuild('0.1.1+20261110090000')!, downloadUrl: 'https://example/arm.dmg'),
    );
    addTearDown(updates.dispose);
    final backend = _FakeBackend(version: '0.1.0+20261103061250', installed: DateTime(2026, 11, 3, 15, 20));
    await tester.pumpWidget(MaterialApp(
      home: Builder(builder: (context) => Scaffold(body: Center(child: TextButton(
        onPressed: () => SettingsScreen.show(context, api: _fakeApi(), backend: backend, updates: updates, onServerChanged: () {}),
        child: const Text('열기'),
      )))),
    ));
    await tester.tap(find.text('열기'));
    await tester.pumpAndSettle();

    expect(find.byType(Dialog), findsOneWidget, reason: 'a modal, with the app dimmed behind it');
    expect(find.text('일반'), findsNWidgets(2), reason: 'the selected section in the list and as the title');
    expect(find.textContaining('0.1.0 · 2026년 11월 3일 빌드'), findsOneWidget);
    expect(find.text('2026년 11월 3일 15:20'), findsOneWidget);
    expect(find.text('아직 확인하지 않았습니다'), findsOneWidget);

    await tester.tap(find.text('업데이트 확인'));
    await tester.pumpAndSettle();
    expect(find.textContaining('새 버전이 있습니다: 0.1.1'), findsOneWidget);
    await tester.tap(find.widgetWithText(FilledButton, '업데이트'));
    await tester.pumpAndSettle();
    expect(installs, ['https://example/arm.dmg']);

    await tester.tap(find.byTooltip('닫기'));
    await tester.pumpAndSettle();
    expect(find.byType(SettingsScreen), findsNothing);
  });

  testWidgets('theme and text size apply to the whole app and are saved on the server', (tester) async {
    tester.view.physicalSize = const Size(1300, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    posted.clear();
    final prefs = AppPrefs();
    await tester.pumpWidget(ZaevisApp(desktopIntegration: false, api: _fakeApi(), prefs: prefs));
    await tester.pumpAndSettle();
    await tester.tap(find.byTooltip('설정'));
    await tester.pumpAndSettle();

    await tester.tap(find.text('시스템').first);
    await tester.pumpAndSettle();
    await tester.tap(find.text('어둡게').last);
    await tester.pumpAndSettle();
    expect(prefs.themeMode, ThemeMode.dark);
    expect(Theme.of(tester.element(find.text('테마'))).brightness, Brightness.dark);
    expect(jsonDecode(posted.last.body), {'appearance': {'theme': 'dark', 'textScale': 1.0, 'locale': 'system'}});

    await tester.tap(find.text('기본'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('크게').last);
    await tester.pumpAndSettle();
    expect(MediaQuery.textScalerOf(tester.element(find.text('테마'))).scale(10), closeTo(12, 0.01));
    expect(jsonDecode(posted.last.body), {'appearance': {'theme': 'dark', 'textScale': 1.2, 'locale': 'system'}});
  });

  testWidgets('choosing English relabels the app at once and saves the language on the server', (tester) async {
    tester.view.physicalSize = const Size(1300, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    posted.clear();
    final prefs = AppPrefs();
    await tester.pumpWidget(ZaevisApp(desktopIntegration: false, api: _fakeApi(), prefs: prefs));
    await tester.pumpAndSettle();
    await tester.tap(find.byTooltip('설정'));
    await tester.pumpAndSettle();
    expect(find.descendant(of: find.byType(SettingsScreen), matching: find.text('화면 언어')), findsOneWidget);

    await tester.tap(find.text('시스템').last);
    await tester.pumpAndSettle();
    await tester.tap(find.text('English').last);
    await tester.pumpAndSettle();
    expect(prefs.locale, 'en');
    expect(jsonDecode(posted.last.body), {'appearance': {'theme': 'system', 'textScale': 1.0, 'locale': 'en'}});
    final settings = find.byType(SettingsScreen);
    expect(find.descendant(of: settings, matching: find.text('Display language')), findsOneWidget);
    expect(find.descendant(of: settings, matching: find.text('Theme')), findsOneWidget);
    expect(find.descendant(of: settings, matching: find.text('화면 언어')), findsNothing);
    expect(find.descendant(of: settings, matching: find.text('테마')), findsNothing);

    await tester.tap(find.text('English').last);
    await tester.pumpAndSettle();
    await tester.tap(find.text('한국어').last);
    await tester.pumpAndSettle();
    expect(find.descendant(of: settings, matching: find.text('테마')), findsOneWidget);
    expect(jsonDecode(posted.last.body)['appearance']['locale'], 'ko');
  });

  testWidgets('transcription follows the user\'s language unless set to auto or another one', (tester) async {
    tester.view.physicalSize = const Size(1300, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    posted.clear();
    await tester.pumpWidget(ZaevisApp(desktopIntegration: false, api: _fakeApi()));
    await tester.pumpAndSettle();
    await tester.tap(find.byTooltip('설정'));
    await tester.pumpAndSettle();
    expect(find.text('주로 쓰는 언어'), findsOneWidget);
    expect(find.text('한국어'), findsOneWidget);

    await _settingsSection(tester, '녹음');
    expect(find.text('전사 언어'), findsOneWidget);
    expect(find.text('주로 쓰는 언어(한국어)로 전사합니다. 일반에서 바꾸면 따라갑니다.'), findsOneWidget);
    await tester.tap(find.text('내 언어 (한국어)'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('자동 감지').last);
    await tester.pumpAndSettle();
    expect(jsonDecode(posted.last.body), {'transcribeLanguage': 'auto'});
  });

  testWidgets('settings shows the OpenRouter re-ranking section, off and local by default', (tester) async {
    tester.view.physicalSize = const Size(1200, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);

    await tester.pumpWidget(ZaevisApp(desktopIntegration: false, api: _fakeApi()));
    await tester.tap(find.byTooltip('설정'));
    await tester.pumpAndSettle();
    await _settingsSection(tester, '검색');

    expect(find.text('의미 검색 (로컬 임베딩)'), findsOneWidget);
    expect(find.text('검색 결과 재정렬 (OpenRouter)'), findsOneWidget);
    expect(find.textContaining('지금 외부로 나가는 요청: 없음'), findsOneWidget);
    expect(find.text('키 삭제'), findsNothing);
    // nothing to save yet: the save button stays disabled until a key is typed
    final save = tester.widget<FilledButton>(find.widgetWithText(FilledButton, '저장'));
    expect(save.onPressed, isNull);

    // the digest section lists detected agents, marks the one that will run, shows the last report
    await _settingsSection(tester, '정리');
    await tester.scrollUntilVisible(find.text('지금 정리하기'), 200, scrollable: _settingsScroll());
    expect(find.text('AI 연결'), findsOneWidget);
    expect(find.descendant(of: find.byType(SettingsScreen), matching: find.text('사용')), findsNothing);
    await tester.ensureVisible(find.text('에이전트 순서'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('에이전트 순서'));
    await tester.pumpAndSettle();
    expect(find.text('Claude Code'), findsOneWidget);
    expect(find.text('Codex CLI'), findsOneWidget);
    expect(find.text('사용'), findsOneWidget);
    // an installed but signed-out CLI says what to do
    // (the chat behind the modal names it too, so look inside the settings only)
    expect(find.descendant(of: find.byType(SettingsScreen), matching: find.textContaining('로그인 필요: 터미널에서 codex login')), findsOneWidget);
    expect(find.textContaining('로그 3줄 추가'), findsOneWidget);
    await tester.ensureVisible(find.text('지금 정리하기'));
    await tester.pumpAndSettle();
    await tester.tap(find.widgetWithText(FilledButton, '실행'));
    await tester.pumpAndSettle();
    expect(posted.where((r) => r.url.path == '/api/digest/run').length, 1);
  });

  testWidgets('the chat microphone: speak, stop, and the words are sent as a line', (tester) async {
    tester.view.physicalSize = const Size(1200, 800);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    addTearDown(() => mockVoiceText = '가장 최근 회의 내용 요약해줘');
    posted.clear();
    final rec = _FakeRecorder();
    await tester.pumpWidget(ZaevisApp(desktopIntegration: false, api: _fakeApi(), recorder: rec));
    await tester.pumpAndSettle();

    await tester.tap(find.byTooltip('말로 하기'));
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.textContaining('듣는 중 0:00'), findsOneWidget);
    expect(find.byTooltip('말 끝내기'), findsOneWidget);

    await tester.tap(find.byTooltip('말 끝내기'));
    // converting / ask spinners — pump frames instead of pumpAndSettle
    for (var i = 0; i < 20; i++) {
      await tester.pump(const Duration(milliseconds: 50));
    }
    expect(rec.stopped, isTrue);
    expect(posted.where((r) => r.url.path == '/api/asr' && r.method == 'POST'), isNotEmpty, reason: 'opens a live ASR session');
    expect(posted.where((r) => r.url.path.endsWith('/stop')), isNotEmpty, reason: 'stops the ASR session');
    final ask = jsonDecode(posted.lastWhere((r) => r.url.path == '/api/ask').body) as Map;
    expect(ask['q'], '가장 최근 회의 내용 요약해줘');
    expect(find.text('가장 최근 회의 내용 요약해줘'), findsWidgets, reason: 'the spoken line shows as the question');
  });

  testWidgets('the chat microphone says so when it heard nothing, and asks for the mic when denied', (tester) async {
    tester.view.physicalSize = const Size(1200, 800);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    mockVoiceText = '';
    addTearDown(() => mockVoiceText = '가장 최근 회의 내용 요약해줘');
    posted.clear();
    final rec = _FakeRecorder();
    await tester.pumpWidget(ZaevisApp(desktopIntegration: false, api: _fakeApi(), recorder: rec));
    await tester.pumpAndSettle();
    await tester.tap(find.byTooltip('말로 하기'));
    await tester.pump(const Duration(milliseconds: 300));
    await tester.tap(find.byTooltip('말 끝내기'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));
    await tester.pump(const Duration(milliseconds: 50));
    expect(find.text('알아들은 말이 없습니다. 다시 말해 주세요.'), findsOneWidget);
    expect(posted.where((r) => r.url.path == '/api/ask'), isEmpty);

    final denied = _FakeRecorder()..permission = false;
    await tester.pumpWidget(ZaevisApp(key: UniqueKey(), desktopIntegration: false, api: _fakeApi(), recorder: denied));
    await tester.pumpAndSettle();
    await tester.tap(find.byTooltip('말로 하기'));
    await tester.pumpAndSettle();
    expect(find.textContaining('마이크 접근이 허용되지 않았습니다'), findsOneWidget);
  });

  testWidgets('record button records, stops, and uploads a WAV to the inbox', (tester) async {
    tester.view.physicalSize = const Size(1200, 800);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    posted.clear();
    final rec = _FakeRecorder();

    await tester.pumpWidget(ZaevisApp(desktopIntegration: false, api: _fakeApi(), recorder: rec));
    await tester.tap(find.byTooltip('녹음'));
    await tester.pumpAndSettle();
    expect(find.text('눌러서 녹음 시작'), findsOneWidget);

    await tester.tap(find.text('녹음 시작'));
    await tester.pump(const Duration(milliseconds: 250));
    expect(find.text('중지하고 올리기'), findsOneWidget);

    await tester.tap(find.text('중지하고 올리기'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));
    await tester.pump(const Duration(milliseconds: 50));
    expect(rec.stopped, isTrue);
    final up = posted.singleWhere((r) => r.url.path == '/api/inbox/audio');
    expect(up.url.queryParameters['name'], endsWith('_녹음.wav'));
    expect(up.bodyBytes.length, 44 + 6); // WAV header + 3 samples
    expect(find.textContaining('전사 대기열에 넣었습니다'), findsOneWidget);
  });

  testWidgets('transcription cancel stops the job the floater is waiting on', (tester) async {
    tester.view.physicalSize = const Size(1200, 800);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    addTearDown(() async {
      mockHoldTranscription = false;
      mockLastAudio = null;
      await tester.pumpWidget(const SizedBox.shrink());
    });
    posted.clear();
    mockHoldTranscription = true;
    final rec = _FakeRecorder();

    await tester.pumpWidget(ZaevisApp(desktopIntegration: false, api: _fakeApi(), recorder: rec));
    await tester.tap(find.byTooltip('녹음'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('녹음 시작'));
    await tester.pump(const Duration(milliseconds: 250));
    await tester.tap(find.text('중지하고 올리기'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));

    expect(find.text('전사 취소'), findsOneWidget);
    expect(find.textContaining('오른쪽 위를 누르면'), findsOneWidget);
    await tester.tap(find.text('전사 취소'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));
    expect(
      posted.where((r) => r.method == 'DELETE' && r.url.path == '/api/inbox/audio' && r.url.queryParameters['name'] == mockLastAudio).length,
      1,
    );
    expect(find.text('전사 취소'), findsNothing);
  });

  testWidgets('record button explains a denied microphone', (tester) async {
    tester.view.physicalSize = const Size(1200, 800);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final rec = _FakeRecorder()..permission = false;

    await tester.pumpWidget(ZaevisApp(desktopIntegration: false, api: _fakeApi(), recorder: rec));
    await tester.tap(find.byTooltip('녹음'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('녹음 시작'));
    await tester.pumpAndSettle();
    expect(find.textContaining('마이크 접근이 허용되지 않았습니다'), findsOneWidget);
    await tester.tap(find.text('취소'));
    await tester.pumpAndSettle();
    expect(find.text('눌러서 녹음 시작'), findsNothing, reason: 'floater closed');
  });

  testWidgets('recording floater stays out of the way and can be dragged', (tester) async {
    tester.view.physicalSize = const Size(1200, 800);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);

    await tester.pumpWidget(ZaevisApp(desktopIntegration: false, api: _fakeApi(), recorder: _FakeRecorder()));
    await tester.pumpAndSettle();
    await tester.tap(find.byTooltip('녹음'));
    await tester.pumpAndSettle();

    final before = tester.getTopLeft(find.text('눌러서 녹음 시작'));
    expect(before.dx, greaterThan(700));
    expect(before.dy, greaterThan(400));

    // the overlay does not take the screen: the search field still receives taps
    await tester.tap(find.byType(TextField).first);
    await tester.pump();
    expect(find.text('눌러서 녹음 시작'), findsOneWidget);

    await tester.drag(find.byIcon(Icons.drag_indicator), const Offset(-160, -120));
    await tester.pump();
    final after = tester.getTopLeft(find.text('눌러서 녹음 시작'));
    expect(after.dx, lessThan(before.dx - 80));
    expect(after.dy, lessThan(before.dy - 60));
  });

  testWidgets('keyboard shortcuts: ⌘2 switches tab, ⌘K returns to search and focuses it, ⌘N opens 한 줄 기록', (tester) async {
    tester.view.physicalSize = const Size(1200, 800);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);

    await tester.pumpWidget(ZaevisApp(desktopIntegration: false, api: _fakeApi()));
    await tester.pumpAndSettle();
    // In-app chords are ⌘ on macOS and Ctrl elsewhere (AppShortcuts.mod).
    final mod = AppShortcuts.nativeMenu ? LogicalKeyboardKey.metaLeft : LogicalKeyboardKey.controlLeft;
    Future<void> cmd(LogicalKeyboardKey key, {bool shift = false}) async {
      await tester.sendKeyDownEvent(mod);
      if (shift) await tester.sendKeyDownEvent(LogicalKeyboardKey.shiftLeft);
      await tester.sendKeyEvent(key);
      if (shift) await tester.sendKeyUpEvent(LogicalKeyboardKey.shiftLeft);
      await tester.sendKeyUpEvent(mod);
      await tester.pumpAndSettle();
    }

    await cmd(LogicalKeyboardKey.digit2);
    expect(find.text('기록 · 하루 · 프로젝트 상태 · 수집된 원본 — 이 앱이 아는 것 전부'), findsOneWidget, reason: 'memory tab header');

    await cmd(LogicalKeyboardKey.keyK);
    expect(find.text('기록을 찾고, 묻고, 파일을 내려받습니다'), findsOneWidget, reason: 'back on search');
    final field = tester.widget<TextField>(find.byType(TextField).first);
    expect(field.focusNode?.hasFocus, isTrue, reason: 'search field focused');

    await cmd(LogicalKeyboardKey.keyN);
    expect(find.text('한 줄 기록'), findsWidgets);
    expect(find.text('무엇을 했고, 왜 그렇게 했는지'), findsOneWidget, reason: 'the add-log dialog is open');
  });

  testWidgets('log line menu edits a line (PUT with its raw text) and deletes one after confirming', (tester) async {
    tester.view.physicalSize = const Size(1200, 800);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    posted.clear();

    await tester.pumpWidget(ZaevisApp(desktopIntegration: false, api: _fakeApi()));
    await tester.tap(find.text('메모리').first);
    await tester.pumpAndSettle();

    // newest first: the 10-08 line (written by the digest) is on top
    await tester.tap(find.byTooltip('줄 메뉴').first);
    await tester.pumpAndSettle();
    await tester.tap(find.text('편집'));
    await tester.pumpAndSettle();
    expect(find.text('줄 편집'), findsOneWidget);
    expect(find.textContaining('출처(2026-10-09_회의)는 그대로'), findsOneWidget);
    await tester.enterText(find.widgetWithText(TextField, '색인 누락'), '고친 줄');
    await tester.tap(find.text('저장'));
    await tester.pumpAndSettle();
    final put = posted.singleWhere((r) => r.method == 'PUT');
    final body = jsonDecode(utf8.decode(put.bodyBytes)) as Map<String, dynamic>;
    expect(body['raw'], '- 10-08 [[notes]] #blocked 색인 누락 (src: 2026-10-09_회의)');
    expect(body['text'], '고친 줄');
    expect(body['date'], '10-08');
    expect(find.text('줄을 고쳤습니다'), findsOneWidget);

    await tester.tap(find.byTooltip('줄 메뉴').first);
    await tester.pumpAndSettle();
    await tester.tap(find.text('지우기'));
    await tester.pumpAndSettle();
    expect(find.text('이 줄을 지울까요?'), findsOneWidget);
    await tester.tap(find.widgetWithText(FilledButton, '지우기'));
    await tester.pumpAndSettle();
    final del = posted.singleWhere((r) => r.method == 'DELETE');
    expect((jsonDecode(utf8.decode(del.bodyBytes)) as Map<String, dynamic>)['raw'], contains('색인 누락'));
  });

  testWidgets('log tab lists newest first and filters to my lines', (tester) async {
    tester.view.physicalSize = const Size(1200, 800);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);

    await tester.pumpWidget(ZaevisApp(desktopIntegration: false, api: _fakeApi()));
    await tester.tap(find.text('메모리').first);
    await tester.pumpAndSettle();

    expect(find.text('색인 누락'), findsOneWidget);
    expect(find.text('색인을 다시 만듦'), findsOneWidget);
    expect(find.textContaining('출처 2026-10-09_회의'), findsOneWidget); // the digest's line links to its origin
    expect(find.text('내 기록'), findsOneWidget);
    expect(find.text('정리'), findsOneWidget);

    await tester.tap(find.text('내가 쓴 줄만'));
    await tester.pumpAndSettle();
    expect(find.text('색인 누락'), findsNothing);
    expect(find.text('색인을 다시 만듦'), findsOneWidget);
  });

  testWidgets('narrow layout uses a bottom navigation bar', (tester) async {
    tester.view.physicalSize = const Size(400, 800);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);

    await tester.pumpWidget(ZaevisApp(desktopIntegration: false, api: _fakeApi()));
    expect(find.byType(NavigationBar), findsOneWidget);
    expect(find.byType(NavigationRail), findsNothing);
  });

  testWidgets('collect tab shows sources with status and the inbox', (tester) async {
    tester.view.physicalSize = const Size(1200, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);

    await tester.pumpWidget(ZaevisApp(desktopIntegration: false, api: _fakeApi()));
    await tester.tap(find.text('연결').first);
    await tester.pumpAndSettle();

    expect(find.text('전사본 (1)'), findsOneWidget);
    await tester.tap(find.text('매일'));
    await tester.pumpAndSettle();
    expect(find.text('git 커밋'), findsOneWidget);
    expect(find.textContaining('커밋 3개'), findsOneWidget);
    expect(find.text('EXTENDED_HISTORY 필요'), findsOneWidget);
    expect(find.text('지금 수집'), findsOneWidget);
  });

  testWidgets('collect shows which source is running instead of only a spinner', (tester) async {
    tester.view.physicalSize = const Size(1200, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    mockCollecting = true;
    addTearDown(() => mockCollecting = false);

    await tester.pumpWidget(ZaevisApp(desktopIntegration: false, api: _fakeApi()));
    await tester.pumpAndSettle();
    await tester.tap(find.text('연결').first);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));
    await tester.tap(find.text('매일'));
    await tester.pump();

    expect(find.textContaining('진행 중'), findsOneWidget);
    expect(find.textContaining('음성 인식 42%'), findsWidgets);
    expect(tester.widget<LinearProgressIndicator>(find.byType(LinearProgressIndicator)).value, closeTo(0.42, 0.001));
    expect(find.text('git 커밋'), findsWidgets);
    expect(find.textContaining('출력 없이'), findsOneWidget);
    expect(find.text('전사 취소'), findsOneWidget);
    await tester.tap(find.text('전사 취소'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));
    expect(
      posted.where((r) => r.method == 'DELETE' && r.url.queryParameters['name'] == '2026-10-30_1424_녹음.wav').length,
      1,
    );
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('a transcript keeps its line breaks; a speaker chip renames that speaker in the file', (tester) async {
    tester.view.physicalSize = const Size(1200, 800);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    posted.clear();
    final original = mockTranscript;
    addTearDown(() => mockTranscript = original);
    const path = 'inbox/transcripts/2026-11-02_1703_녹음.txt';

    await tester.pumpWidget(MaterialApp(home: FileScreen(api: _fakeApi(), path: path)));
    await tester.pumpAndSettle();
    final shown = tester.widget<SelectableText>(find.byType(SelectableText)).textSpan!.toPlainText();
    expect(shown, contains('[A] 안녕하세요.\n오늘은 색인 얘기입니다.\n\n[B] 네, 좋아요.'), reason: 'line breaks stay');
    expect(find.widgetWithText(ActionChip, 'A'), findsOneWidget);
    expect(find.widgetWithText(ActionChip, 'B'), findsOneWidget);

    await tester.tap(find.widgetWithText(ActionChip, 'A'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField), '재박');
    await tester.tap(find.text('바꾸기'));
    await tester.pumpAndSettle();
    expect(jsonDecode(posted.last.body), {'path': path, 'names': {'A': '재박'}});
    expect(find.widgetWithText(ActionChip, '재박'), findsOneWidget, reason: 'the view reloads with the new name');
    expect(tester.widget<SelectableText>(find.byType(SelectableText)).textSpan!.toPlainText(), contains('[재박] 안녕하세요.'));
  });

  testWidgets('a transcript without speakers offers 화자 붙이기: confirm, progress, then the labeled text', (tester) async {
    tester.view.physicalSize = const Size(1200, 800);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    posted.clear();
    final original = mockTranscript;
    mockTranscript = '# 녹음\n\n(whisperX 자동 전사)\n\n안녕하세요. 네, 좋아요.\n';
    addTearDown(() {
      mockTranscript = original;
      mockInboxJobs = const [];
    });
    const path = 'inbox/transcripts/2026-10-30_1424_녹음.txt';

    await tester.pumpWidget(MaterialApp(home: FileScreen(api: _fakeApi(), path: path)));
    await tester.pumpAndSettle();
    expect(find.text('말한 사람이 표시되지 않은 전사본입니다.'), findsOneWidget);
    await tester.tap(find.text('화자 붙이기'));
    await tester.pumpAndSettle();
    expect(find.textContaining('남겨 둔 원본 녹음을 다시 인식해'), findsOneWidget);
    await tester.tap(find.text('붙이기'));
    await tester.pump();
    await tester.pump();
    expect(jsonDecode(posted.last.body), {'path': path});
    await tester.pump(const Duration(seconds: 2));
    await tester.pump();
    expect(find.text('화자 붙이는 중 · 다시 인식 · 음성 인식 30%'), findsOneWidget);

    mockTranscript = '# 녹음\n\n(whisperX 자동 전사)\n\n[A] 안녕하세요.\n\n[B] 네, 좋아요.\n';
    mockInboxJobs = [
      {'file': '2026-10-30_1424_녹음.txt', 'kind': 'speakers', 'state': 'done', 'fraction': 1},
    ];
    await tester.pump(const Duration(seconds: 2));
    await tester.pumpAndSettle();
    expect(find.widgetWithText(ActionChip, 'A'), findsOneWidget, reason: 'the file reloads with speakers');
    expect(find.text('화자 다시 붙이기'), findsOneWidget);
  });

  testWidgets('settings: speakers work without an account; the quiet/fast switch saves', (tester) async {
    tester.view.physicalSize = const Size(1200, 1400);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    posted.clear();
    mockWhisperx = true;
    mockSpeakers = {'enabled': true, 'state': 'missing', 'downloadMb': 33, 'hfReady': false};
    addTearDown(() {
      mockWhisperx = false;
      mockSpeakers = null;
    });

    await tester.pumpWidget(ZaevisApp(desktopIntegration: false, api: _fakeApi(), backend: _FakeBackend()));
    await tester.pumpAndSettle();
    await tester.tap(find.byTooltip('설정'));
    await tester.pumpAndSettle();
    await _settingsSection(tester, '녹음');
    await tester.ensureVisible(find.text('화자 구분'));
    await tester.pumpAndSettle();
    expect(find.textContaining('계정 없이 이 맥에서 구분합니다. 첫 녹음 때 화자 모델(약 33MB)'), findsOneWidget);
    expect(find.text('Hugging Face 모델로 구분 (선택)'), findsOneWidget);

    await tester.tap(find.widgetWithText(SwitchListTile, '빠르게 전사'));
    await tester.pumpAndSettle();
    expect(jsonDecode(posted.last.body), {'transcribeSpeed': 'fast'});
    await tester.tap(find.widgetWithText(SwitchListTile, '화자 구분'));
    await tester.pumpAndSettle();
    expect(jsonDecode(posted.last.body), {'speakers': false});
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('settings: speaker login opens Hugging Face instead of asking for a token', (tester) async {
    tester.view.physicalSize = const Size(1200, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    posted.clear();

    await tester.pumpWidget(ZaevisApp(desktopIntegration: false, api: _fakeApi(), backend: _FakeBackend()));
    await tester.pumpAndSettle();
    await tester.tap(find.byTooltip('설정'));
    await tester.pumpAndSettle();
    await _settingsSection(tester, '녹음');
    final login = find.text('로그인');
    await tester.ensureVisible(login);
    await tester.pumpAndSettle();
    expect(find.textContaining('HF_TOKEN'), findsNothing);
    expect(find.textContaining('글이 저장된 뒤에'), findsOneWidget);
    await tester.tap(login);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));
    expect(posted.any((r) => r.url.path == '/api/hf/login'), isTrue);
    expect(find.textContaining('ABCD-EFGH'), findsOneWidget);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('collect tab: the shell-history card turns zsh timestamps on after confirming', (tester) async {
    tester.view.physicalSize = const Size(1200, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    posted.clear();

    await tester.pumpWidget(ZaevisApp(desktopIntegration: false, api: _fakeApi()));
    await tester.tap(find.text('연결').first);
    await tester.pumpAndSettle();
    await tester.tap(find.text('매일'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('셸 명령 이력'));
    await tester.pumpAndSettle();
    expect(find.text('시각 기록 켜기'), findsOneWidget);
    expect(find.text('git 커밋'), findsOneWidget);

    // cancel: nothing is sent
    await tester.tap(find.text('시각 기록 켜기'));
    await tester.pumpAndSettle();
    expect(find.text('셸 설정에 한 줄 추가'), findsOneWidget);
    expect(find.textContaining('setopt EXTENDED_HISTORY  # zaevis'), findsOneWidget);
    await tester.tap(find.text('취소'));
    await tester.pumpAndSettle();
    expect(posted, isEmpty);

    // confirm: one POST, and the card says when it takes effect
    await tester.tap(find.text('시각 기록 켜기'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('추가'));
    await tester.pumpAndSettle();
    expect(posted.map((r) => '${r.method} ${r.url.path}').toList(), ['POST /api/sources/shell-history/enable-timestamps']);
    expect(find.text('/h/.zshrc에 추가했습니다. 새 터미널부터 시각이 남습니다.'), findsWidgets);
  });

  testWidgets('onboarding: sources match today\'s connectors; after setup it lists what to do next and opens the app', (tester) async {
    tester.view.physicalSize = const Size(900, 1100);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    posted.clear();
    addTearDown(() => mockKiwiInstalled = false);
    final backend = _FakeBackend();
    var done = false;

    await tester.pumpWidget(MaterialApp(home: OnboardingScreen(backend: backend, api: _fakeApi(), onDone: () => done = true)));
    await tester.pumpAndSettle();
    expect(find.text('에이전트 세션'), findsOneWidget);
    expect(find.text('Claude Code 세션'), findsNothing);
    expect(find.textContaining('근거를 달아 묻고(질문)'), findsOneWidget);

    await tester.tap(find.text('터미널 명령 이력'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('시작'));
    await tester.pumpAndSettle();

    expect(backend.runs.first, containsAllInOrder(['setup', '--yes', '--disable', 'shell-history']));
    final setup = backend.runs.first;
    expect(setup[setup.indexOf('--language') + 1], isNotEmpty, reason: 'the language asked on first run (from the system by default)');
    expect(backend.runs.first, isNot(contains('claude-code')));
    expect(posted.map((r) => r.url.path).toList(), ['/api/collect']);
    expect(find.text('준비됐습니다'), findsOneWidget);
    expect(find.text('다음에 할 것'), findsOneWidget);
    expect(find.text('연결 탭에서 소스 확인'), findsOneWidget);
    expect(find.text('메모리 탭에서 기록'), findsOneWidget);
    expect(find.text('리포트 켜기'), findsOneWidget);
    expect(find.text('시작'), findsNothing);
    // the first digest need not wait for Monday
    expect(find.text('첫 정리 해 보기'), findsOneWidget);
    expect(find.textContaining('Claude Code가 방금 모은 원본을 읽고'), findsOneWidget);
    await tester.ensureVisible(find.text('첫 정리 시작'));
    await tester.tap(find.text('첫 정리 시작'));
    await tester.pumpAndSettle();
    expect(posted.map((r) => r.url.path).toList(), ['/api/collect', '/api/digest/run']);
    expect(find.textContaining('첫 정리를 시작했습니다'), findsOneWidget);
    expect(done, isFalse);
    await tester.ensureVisible(find.text('앱 열기'));
    await tester.tap(find.text('앱 열기'));
    expect(done, isTrue);
  });

  testWidgets('log tab FAB adds a line with tag and project', (tester) async {
    tester.view.physicalSize = const Size(1200, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    posted.clear();

    await tester.pumpWidget(ZaevisApp(desktopIntegration: false, api: _fakeApi()));
    await tester.tap(find.text('메모리').first);
    await tester.pumpAndSettle();
    await tester.tap(find.text('한 줄 기록'));
    await tester.pumpAndSettle();

    await tester.enterText(find.byType(TextField).first, 'README 정리');
    await tester.tap(find.descendant(of: find.byType(AlertDialog), matching: find.text('결정')));
    await tester.tap(find.widgetWithText(ActionChip, 'notes'));
    await tester.pump();
    await tester.tap(find.descendant(of: find.byType(AlertDialog), matching: find.text('저장')));
    await tester.pumpAndSettle();

    expect(posted, hasLength(1));
    final body = jsonDecode(posted.single.body) as Map<String, dynamic>;
    expect(body['text'], 'README 정리');
    expect(body['tags'], ['decision']);
    expect(body['projects'], ['notes']);
    expect(posted.single.headers['x-zaevis'], '1');
  });

  testWidgets('knowledge panel: with sources waiting it offers 지금 정리하기, and the chat says the same', (tester) async {
    tester.view.physicalSize = const Size(1200, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    addTearDown(() => mockKnowledge = _knowledgeWithReview);
    mockKnowledge = {..._knowledgeWithReview, 'review': <Object>[]};
    posted.clear();

    await tester.pumpWidget(ZaevisApp(desktopIntegration: false, api: _fakeApi()));
    await tester.pumpAndSettle();
    expect(find.textContaining('마지막 정리 뒤 원본 5일 치와 전사본·세션 1개가 쌓였습니다'), findsOneWidget, reason: 'the empty chat shows the next step too');

    await tester.tap(find.text('메모리').first);
    await tester.pumpAndSettle();
    expect(find.text('지식화 현황'), findsOneWidget);
    expect(find.text('원본 5일 치 · 전사본·세션 1개'), findsOneWidget);
    expect(find.text('마지막 정리 10-20'), findsOneWidget);
    expect(find.text('기다리는 제안 없음'), findsOneWidget);
    await tester.tap(find.widgetWithText(FilledButton, '지금 정리하기'));
    await tester.pumpAndSettle();
    final run = posted.where((r) => r.url.path == '/api/digest/run').toList();
    expect(run, hasLength(1));
    expect(jsonDecode(run.single.body), {'scope': 'daily'}, reason: 'collect first, then the days since the last digest');
    expect(find.text('정리를 시작했습니다. 지금까지의 기록을 먼저 수집한 뒤 로그로 정리합니다(몇 분).'), findsOneWidget);
  });

  testWidgets('log tab shows the pending proposal; the review screen applies only the chosen lines', (tester) async {
    tester.view.physicalSize = const Size(1200, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    posted.clear();

    await tester.pumpWidget(ZaevisApp(desktopIntegration: false, api: _fakeApi()));
    await tester.tap(find.text('메모리').first);
    await tester.pumpAndSettle();
    expect(find.textContaining('검토를 기다립니다 — 로그 2줄, 프로젝트 1개'), findsOneWidget, reason: 'the knowledge panel names the stuck step');
    expect(find.text('로그 2줄 · 프로젝트 1개'), findsOneWidget, reason: 'step 3 of the strip');

    await tester.tap(find.widgetWithText(FilledButton, '검토하기'));
    await tester.pumpAndSettle();
    expect(find.text('정리 결과 검토'), findsOneWidget);
    expect(find.text('프로젝트 2개 · 로그 2줄'), findsOneWidget);
    expect(find.text('notes'), findsOneWidget, reason: 'one folded group per project');
    expect(find.text('프로젝트 없음'), findsOneWidget);
    expect(find.text('정리 분리'), findsNothing, reason: 'lines stay folded until a group is opened');

    // drop the line without a project; keep the notes group (its line and page) and the inbox move
    await tester.tap(find.text('프로젝트 없음'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('토큰 상한'));
    await tester.pump();
    expect(find.text('로그 0/1줄'), findsOneWidget);
    expect(find.text('선택 3개'), findsOneWidget);

    await tester.tap(find.text('선택한 것 적용'));
    await tester.pumpAndSettle();
    final body = jsonDecode(posted.single.body) as Map<String, dynamic>;
    expect(body['action'], 'apply');
    expect(body['lines'], [0]);
    expect(body.containsKey('projects'), isFalse); // all projects = omitted
    expect(body['summaries'], isTrue);
    expect(body['processed'], isTrue);
    expect(find.text('정리 결과 검토'), findsNothing); // back on the log
  });

  testWidgets('search filters hits by source kind', (tester) async {
    tester.view.physicalSize = const Size(1200, 800);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);

    await tester.pumpWidget(ZaevisApp(desktopIntegration: false, api: _fakeApi()));
    await tester.enterText(find.byType(TextField), '색인');
    await tester.testTextInput.receiveAction(TextInputAction.search);
    await tester.pumpAndSettle();

    expect(find.text('찾은 기록 2건'), findsOneWidget);
    await tester.tap(find.text('모두 보기 (2건)'));
    await tester.pumpAndSettle();
    expect(find.text('"색인" 검색 결과'), findsOneWidget);
    expect(find.text('2건'), findsOneWidget);
    expect(find.widgetWithText(FilterChip, 'git 커밋 1'), findsOneWidget);
    await tester.tap(find.widgetWithText(FilterChip, '한 줄 기록 1'));
    await tester.pumpAndSettle();
    expect(find.text('1 / 2건'), findsOneWidget);
    expect(find.text('무관한 줄'), findsOneWidget);
    expect(find.text('색인할 파일이 빠져서'), findsNothing);

    await tester.tap(find.widgetWithText(FilterChip, '한 줄 기록 1')); // kind filter off again
    SearchScreen.clock = () => DateTime(2026, 10, 27);
    addTearDown(() => SearchScreen.clock = DateTime.now);
    await tester.tap(find.widgetWithText(ChoiceChip, '7일')); // 10-09 is out; the 2026-10 month file counts by its last day
    await tester.pumpAndSettle();
    expect(find.text('1 / 2건'), findsOneWidget);
    expect(find.text('무관한 줄'), findsOneWidget);
    expect(find.text('색인할 파일이 빠져서'), findsNothing);

    SearchScreen.clock = () => DateTime(2026, 11, 15);
    await tester.tap(find.widgetWithText(ChoiceChip, '이번 달'));
    await tester.pumpAndSettle();
    expect(find.textContaining('전체 2건'), findsOneWidget);
    await tester.tap(find.text('필터 지우기'));
    await tester.pumpAndSettle();
    expect(find.text('2건'), findsOneWidget);
  });

  testWidgets('an empty latin search says to ask in Korean', (tester) async {
    tester.view.physicalSize = const Size(1200, 800);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    mockSearchEmpty = true;
    indexPolls = 5;
    addTearDown(() {
      mockSearchEmpty = false;
      indexPolls = 0;
    });

    await tester.pumpWidget(ZaevisApp(desktopIntegration: false, api: _fakeApi()));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField), 'rosetta');
    await tester.testTextInput.receiveAction(TextInputAction.search);
    await tester.pumpAndSettle();
    expect(find.textContaining('한글로 물어보세요'), findsOneWidget);
  });

  testWidgets('settings: notification switch saves; the hotkey dialog records ⌘⇧J', (tester) async {
    tester.view.physicalSize = const Size(1200, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    posted.clear();
    mockHotkey = '';

    await tester.pumpWidget(ZaevisApp(desktopIntegration: false, api: _fakeApi()));
    await tester.tap(find.byTooltip('설정'));
    await tester.pumpAndSettle();

    // 일반 opens first; a non-lazy ListView already holds every child, so scroll until the tile is actually hit-testable
    await tester.dragUntilVisible(find.text('시스템 알림').hitTestable(), _settingsScroll(), const Offset(0, -250));
    await tester.tap(find.text('시스템 알림'));
    await tester.pumpAndSettle();
    expect(jsonDecode(posted.single.body), {'notifications': false});

    await _settingsSection(tester, '단축키');
    await tester.dragUntilVisible(find.text('바꾸기').last.hitTestable(), _settingsScroll(), const Offset(0, -250));
    await tester.tap(find.text('바꾸기').last);
    await tester.pumpAndSettle();
    expect(find.text('전역 단축키 바꾸기'), findsOneWidget);

    await tester.sendKeyDownEvent(LogicalKeyboardKey.metaLeft);
    await tester.sendKeyDownEvent(LogicalKeyboardKey.shiftLeft);
    await tester.sendKeyDownEvent(LogicalKeyboardKey.keyJ);
    await tester.pump();
    expect(find.text(HotkeySpec.label('meta+shift+j')), findsOneWidget);
    await tester.sendKeyUpEvent(LogicalKeyboardKey.keyJ);
    await tester.sendKeyUpEvent(LogicalKeyboardKey.shiftLeft);
    await tester.sendKeyUpEvent(LogicalKeyboardKey.metaLeft);

    await tester.tap(find.descendant(of: find.byType(AlertDialog), matching: find.text('저장')));
    await tester.pumpAndSettle();
    expect(jsonDecode(posted.last.body), {'hotkey': 'meta+shift+j'});
    expect(find.text(HotkeySpec.label('meta+shift+j')), findsOneWidget); // now listed under 단축키
  });

  testWidgets('index sheet shows the phase and file counts while refreshing, then completion', (tester) async {
    tester.view.physicalSize = const Size(1200, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    indexPolls = 0;
    mockKiwiInstalled = false;

    await tester.pumpWidget(ZaevisApp(desktopIntegration: false, api: _fakeApi()));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));
    indexPolls = 0;
    await tester.tap(find.text('색인'));
    // not pumpAndSettle: the spinner in the button animates until the 2s poll fires
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 400));

    expect(find.text('본문 읽는 중 20/40 파일'), findsOneWidget);
    expect(find.textContaining('30%'), findsOneWidget); // 0.6 × 20/40
    expect(find.text('색인 중…'), findsOneWidget);
    final bar = tester.widget<LinearProgressIndicator>(find.byType(LinearProgressIndicator));
    expect(bar.value, closeTo(0.3, 0.001));

    await tester.pump(const Duration(seconds: 2)); // poll → finished
    await tester.pumpAndSettle();
    expect(find.text('색인 완료'), findsOneWidget);
    expect(find.text('색인 갱신'), findsOneWidget);
    // the Kiwi warning is a Korean row with the terminal hint (no bundle on the web), never AutoRAG's English message
    expect(find.text('키워드 분석'), findsOneWidget);
    expect(find.textContaining('공백 기준 — 조사·어미가 붙은 말(인증서를)'), findsOneWidget);
    expect(find.textContaining("zaevis ext install kiwi"), findsOneWidget);
    expect(find.textContaining('needs the Kiwi native library'), findsNothing);
    expect(find.text('Kiwi 설치'), findsNothing);
  });

  testWidgets('index sheet in the packaged app offers the Kiwi install button, which runs ext install kiwi', (tester) async {
    tester.view.physicalSize = const Size(1200, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    indexPolls = 5; // past the "refreshing" first answer
    mockKiwiInstalled = false;
    final backend = _FakeBackend();

    await tester.pumpWidget(ZaevisApp(desktopIntegration: false, api: _fakeApi(), backend: backend));
    await tester.pumpAndSettle();
    await tester.tap(find.text('색인'));
    await tester.pumpAndSettle();
    expect(find.textContaining('공백 기준'), findsOneWidget);
    await tester.tap(find.text('Kiwi 설치'));
    await tester.pumpAndSettle();
    expect(backend.ran, anyElement(equals(['ext', 'install', 'kiwi'])));
    expect(find.textContaining('Kiwi 0.24.1 설치 완료'), findsOneWidget);
    final title = find.text('한국어 형태소 분석 (Kiwi) 설치');
    final before = tester.getTopLeft(title);
    expect(before.dx, greaterThan(700), reason: 'the install log floats at the bottom right');
    expect(before.dy, greaterThan(400));
    expect(find.text('색인 갱신'), findsOneWidget, reason: 'the sheet underneath stays usable');
    await tester.drag(find.byIcon(Icons.drag_indicator), const Offset(-160, -100));
    await tester.pump();
    expect(tester.getTopLeft(title).dx, lessThan(before.dx - 80));
    await tester.tap(find.text('완료 · 닫기'));
    await tester.pumpAndSettle();
    // installed now, but the index was built without it: the row says to rebuild
    expect(find.textContaining('Kiwi 설치됨 — 처음부터 다시 색인하면'), findsOneWidget);
    expect(find.text('Kiwi 설치'), findsNothing);
  });

  testWidgets('settings: the Kiwi tile installs through the bundle and then offers the rebuild from scratch', (tester) async {
    tester.view.physicalSize = const Size(1200, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    mockKiwiInstalled = false;
    posted.clear();
    final backend = _FakeBackend();

    await tester.pumpWidget(ZaevisApp(desktopIntegration: false, api: _fakeApi(), backend: backend));
    await tester.pumpAndSettle();
    await tester.tap(find.byTooltip('설정'));
    await tester.pumpAndSettle();
    await _settingsSection(tester, '검색');
    final tile = find.widgetWithText(ListTile, '한국어 형태소 분석 (Kiwi)');
    await tester.dragUntilVisible(tile, _settingsScroll(), const Offset(0, -250));
    await tester.pumpAndSettle();
    expect(find.textContaining('129MB 다운로드'), findsOneWidget);
    await tester.tap(find.descendant(of: tile, matching: find.text('설치')));
    await tester.pumpAndSettle();
    expect(backend.ran, anyElement(equals(['ext', 'install', 'kiwi'])));
    await tester.tap(find.text('완료 · 닫기'));
    await tester.pumpAndSettle();
    expect(find.text('처음부터 다시 색인할까요?'), findsOneWidget);
    await tester.tap(find.text('다시 색인'));
    await tester.pumpAndSettle();
    final rebuild = posted.where((r) => r.url.path == '/api/index' && r.method == 'POST').toList();
    expect(rebuild.length, 1);
    expect(jsonDecode(rebuild.single.body), {'force': true});
    expect(find.textContaining('Kiwi 설치됨 — 처음부터 다시 색인하면'), findsOneWidget, reason: 'the tile reloads with the server\'s new status');
  });

  testWidgets('launch splash: collect → index → digest with times; opens by itself when done, or at once on "바로 열기" with the progress flown to a pill at the top', (tester) async {
    var gets = 0;
    final now = DateTime.now().toUtc();
    String at(int s) => now.subtract(Duration(seconds: s)).toIso8601String();
    final api = WorklogApi(
      baseUrl: 'http://127.0.0.1:4710',
      client: MockClient((req) async {
        if (req.url.path != '/api/launch') return _json({'error': 'not_found'}, 404);
        if (req.method == 'POST') return _json({'running': true}, 202);
        gets++;
        final done = gets >= 3;
        return _json({
          'running': !done,
          'launch': {
            'startedAt': at(40),
            if (done) 'finishedAt': at(0),
            'steps': [
              {'name': 'collect', 'state': 'done', 'note': '2일 치 새 기록', 'startedAt': at(40), 'finishedAt': at(33)},
              {'name': 'index', 'state': 'done', 'startedAt': at(33), 'finishedAt': at(21)},
              {'name': 'digest', 'state': done ? 'done' : 'running', 'startedAt': at(21), if (done) 'finishedAt': at(0), if (done) 'note': '로그 12줄 적용'},
            ],
          },
        });
      }),
    );
    Future<void> show() => tester.pumpWidget(MaterialApp(
          localizationsDelegates: AppLocalizations.localizationsDelegates,
          supportedLocales: AppLocalizations.supportedLocales,
          locale: const Locale('ko'),
          home: LaunchGate(
            api: api,
            poll: const Duration(milliseconds: 100),
            linger: const Duration(seconds: 1),
            child: const Scaffold(body: Center(child: Text('홈 화면'))),
          ),
        ));
    await show();
    await tester.pump();
    await tester.pump();
    expect(find.text('기록 수집'), findsOneWidget);
    expect(find.text('2일 치 새 기록'), findsOneWidget);
    expect(find.text('7초'), findsOneWidget, reason: 'how long the collect took');
    expect(find.text('12초'), findsOneWidget);
    expect(find.textContaining('보통 2~3분'), findsOneWidget, reason: 'the digest is running: its usual length');
    expect(find.text('바로 열어도 정리는 뒤에서 계속됩니다.'), findsOneWidget);
    expect(find.text('홈 화면'), findsNothing, reason: 'the home waits behind the splash');
    await tester.pump(const Duration(milliseconds: 100));
    await tester.pump(const Duration(milliseconds: 100));
    await tester.pumpAndSettle();
    expect(find.text('홈 화면'), findsOneWidget, reason: 'the app opens by itself once the launch run is over');
    expect(find.text('기록 수집'), findsNothing);

    // "바로 열기": the home now, the progress as a pill at the top that keeps polling and then fades out
    gets = -100;
    await tester.pumpWidget(const SizedBox.shrink());
    await show();
    await tester.pump();
    await tester.pump();
    await tester.tap(find.byKey(const ValueKey('launch-open-now')));
    await tester.pump(const Duration(milliseconds: 600)); // the flight; the spinner never settles
    expect(find.text('홈 화면'), findsOneWidget);
    expect(find.byKey(const ValueKey('launch-pill')), findsOneWidget);
    expect(find.textContaining('지식화 (하루 정리) 중 · '), findsOneWidget);
    await tester.pump(const Duration(milliseconds: 100));
    await tester.pump(const Duration(milliseconds: 500));
    expect(tester.getTopLeft(find.byKey(const ValueKey('launch-pill'))).dy, lessThan(40), reason: 'flown to the top');
    await tester.tap(find.byKey(const ValueKey('launch-pill')));
    await tester.pump(const Duration(milliseconds: 600)); // the flight; the spinner never settles
    expect(find.text('기록 수집'), findsOneWidget, reason: 'the pill opens into the steps');
    await tester.tap(find.byKey(const ValueKey('launch-collapse')));
    await tester.pump(const Duration(milliseconds: 600)); // the flight; the spinner never settles
    gets = 10; // the server says it is over
    await tester.pump(const Duration(milliseconds: 100));
    await tester.pump();
    expect(find.text('정리 끝 · 로그 12줄 적용'), findsOneWidget);
    await tester.pump(const Duration(seconds: 1));
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('launch-pill')), findsNothing, reason: 'gone a moment after the run');
    expect(find.text('홈 화면'), findsOneWidget);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('a digest started from the app (button, chat) shows the same pill at the top until it ends', (tester) async {
    var running = false;
    final started = DateTime.now().toUtc().subtract(const Duration(seconds: 75)).toIso8601String();
    final api = WorklogApi(
      baseUrl: 'http://127.0.0.1:4710',
      client: MockClient((req) async {
        switch (req.url.path) {
          case '/api/digest/run':
            return _json({'started': true, 'scope': 'daily'}, 202);
          case '/api/digest':
            return _json({
              'running': running,
              if (running) 'startedAt': started,
              if (running) 'scope': 'daily',
              'setting': {'agent': 'auto'},
              'last': {'lastRun': '2026-11-04T10:00:00Z', 'agent': 'claude', 'ok': true, 'report': '로그 5줄 적용\n\n자세히'},
            });
          default:
            return _json({'error': 'not_found'}, 404);
        }
      }),
    );
    await tester.pumpWidget(MaterialApp(
      localizationsDelegates: AppLocalizations.localizationsDelegates,
      supportedLocales: AppLocalizations.supportedLocales,
      locale: const Locale('ko'),
      home: LaunchGate(api: api, enabled: false, poll: const Duration(milliseconds: 100), linger: const Duration(seconds: 1), child: const Scaffold(body: Text('홈 화면'))),
    ));
    await tester.pump();
    await tester.pump();
    expect(find.byKey(const ValueKey('digest-pill')), findsNothing, reason: 'nothing running when the home opens');
    running = true;
    await api.runDigest(); // what "지금 정리하기" calls
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 400));
    expect(find.textContaining('지식화 (하루 정리) 중 · 1분 1'), findsOneWidget);
    running = false;
    await tester.pump(const Duration(milliseconds: 200));
    await tester.pump(const Duration(milliseconds: 400));
    expect(find.text('정리 끝 · 로그 5줄 적용'), findsOneWidget);
    await tester.pump(const Duration(seconds: 1));
    await tester.pump(const Duration(milliseconds: 400));
    expect(find.byKey(const ValueKey('digest-pill')), findsNothing, reason: 'gone a moment after it ends');
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('the installed app runs the launch once after the server is up, then opens the home shell', (tester) async {
    tester.view.physicalSize = const Size(1200, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    posted.clear();
    await tester.pumpWidget(ZaevisApp(desktopIntegration: false, api: _fakeApi(), backend: _FakeBackend()));
    await tester.pumpAndSettle();
    expect(posted.where((r) => r.url.path == '/api/launch').length, 1);
    expect(find.byKey(const ValueKey('launch-scrim')), findsNothing, reason: 'done → the home shell alone');
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('onboarding installs Kiwi before the first collect when the box is ticked', (tester) async {
    tester.view.physicalSize = const Size(1000, 1100);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    mockKiwiInstalled = false;
    posted.clear();
    final backend = _FakeBackend(configured: false);

    await tester.pumpWidget(ZaevisApp(desktopIntegration: false, api: _fakeApi(), backend: backend));
    await tester.pumpAndSettle();
    expect(find.text('한국어 형태소 분석 (Kiwi) 설치'), findsOneWidget);
    expect(tester.widget<CheckboxListTile>(find.widgetWithText(CheckboxListTile, '한국어 형태소 분석 (Kiwi) 설치')).value, isTrue);
    await tester.tap(find.text('시작'));
    await tester.pumpAndSettle();
    expect(backend.ran.first.first, 'setup');
    expect(backend.ran[1], ['ext', 'install', 'kiwi'], reason: 'before the server and the first collect, so the first index already uses Kiwi');
    expect(posted.where((r) => r.url.path == '/api/collect').length, 1);
  });

  testWidgets('collect tab: a connector preset fills the form, adds the source and collects it once', (tester) async {
    tester.view.physicalSize = const Size(1200, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    posted.clear();

    await tester.pumpWidget(ZaevisApp(desktopIntegration: false, api: _fakeApi()));
    await tester.tap(find.text('연결').first);
    await tester.pumpAndSettle();
    await tester.tap(find.text('매일'));
    await tester.pumpAndSettle();
    await tester.dragUntilVisible(find.text('커넥터 추가').hitTestable(), find.descendant(of: find.byType(ListView), matching: find.byType(Scrollable)).first, const Offset(0, -250));
    await tester.tap(find.text('커넥터 추가'));
    await tester.pumpAndSettle();

    expect(find.text('추가하고 수집'), findsOneWidget);
    await tester.tap(find.text('폴더의 노트 (Markdown·텍스트)'));
    await tester.pumpAndSettle();
    expect(find.text('notes'), findsOneWidget); // name filled from the preset
    expect(find.textContaining('{fromDate}'), findsWidgets);

    await tester.tap(find.text('추가하고 수집'));
    await tester.pumpAndSettle();
    expect(posted.map((r) => r.url.path).toList(), ['/api/sources', '/api/collect']);
    final added = jsonDecode(posted.first.body) as Map<String, dynamic>;
    expect(added['name'], 'notes');
    expect(added['command'], contains('-newermt {fromDate}'));
    expect(jsonDecode(posted.last.body), {'sources': ['notes']});
  });

  testWidgets('collect tab: external sources show install hints, and connecting Obsidian sends the vault path', (tester) async {
    tester.view.physicalSize = const Size(1200, 1400);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    posted.clear();
    mockObsidianConfigured = false;

    await tester.pumpWidget(ZaevisApp(desktopIntegration: false, api: _fakeApi()));
    await tester.tap(find.text('연결').first);
    await tester.pumpAndSettle();
    await tester.tap(find.text('바깥'));
    await tester.pumpAndSettle();
    final list = find.descendant(of: find.byType(ListView), matching: find.byType(Scrollable)).first;
    await tester.dragUntilVisible(find.text('외부 소스 (AutoRAG)').hitTestable(), list, const Offset(0, -250));
    await tester.pumpAndSettle();

    // not installed → the card says so and offers the install command
    expect(find.text('미설치 — slacrawl 명령이 없습니다'), findsOneWidget);
    await tester.dragUntilVisible(find.text('Slack').hitTestable(), list, const Offset(0, -250));
    await tester.tap(find.text('Slack'));
    await tester.pumpAndSettle();
    expect(find.text('npm install -g slacrawl'), findsOneWidget);
    expect(find.text('설치 명령 복사'), findsOneWidget);
    expect(find.widgetWithText(FilledButton, '연결'), findsNothing, reason: 'no connect form without the CLI');

    // connect Obsidian
    await tester.dragUntilVisible(find.text('Obsidian 볼트').hitTestable(), list, const Offset(0, -250));
    await tester.tap(find.text('Obsidian 볼트'));
    await tester.pumpAndSettle();
    expect(find.descendant(of: find.byKey(const ValueKey('ext-obsidian')), matching: find.text('연결 안 됨')), findsOneWidget);
    await tester.enterText(find.widgetWithText(TextField, '볼트 폴더 *'), '/tmp/vault');
    await tester.dragUntilVisible(find.widgetWithText(FilledButton, '연결').hitTestable(), list, const Offset(0, -250));
    await tester.tap(find.widgetWithText(FilledButton, '연결'));
    await tester.pumpAndSettle();

    final put = posted.singleWhere((r) => r.url.path == '/api/datasources/obsidian');
    expect(put.method, 'PUT');
    expect(jsonDecode(put.body), {'enabled': true, 'connector': {'vaultPath': '/tmp/vault'}, 'description': ''});
    // after the reload the card is connected with its sync record
    expect(find.textContaining('연결됨 · 동기화'), findsOneWidget);
    expect(find.textContaining('조각 2개'), findsOneWidget);
  });

  testWidgets('collect tab: a connected external source can be synced, toggled off and removed', (tester) async {
    tester.view.physicalSize = const Size(1200, 1400);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    posted.clear();
    mockObsidianConfigured = true;

    await tester.pumpWidget(ZaevisApp(desktopIntegration: false, api: _fakeApi()));
    await tester.tap(find.text('연결').first);
    await tester.pumpAndSettle();
    await tester.tap(find.text('바깥'));
    await tester.pumpAndSettle();
    final list = find.descendant(of: find.byType(ListView), matching: find.byType(Scrollable)).first;
    await tester.dragUntilVisible(find.text('Obsidian 볼트').hitTestable(), list, const Offset(0, -250));
    await tester.tap(find.text('Obsidian 볼트'));
    await tester.pumpAndSettle();
    expect(find.widgetWithText(TextField, '볼트 폴더 *'), findsOneWidget);
    expect(tester.widget<TextField>(find.widgetWithText(TextField, '볼트 폴더 *')).controller!.text, '/tmp/vault');

    await tester.dragUntilVisible(find.text('지금 동기화').hitTestable(), list, const Offset(0, -250));
    await tester.tap(find.text('지금 동기화'));
    await tester.pumpAndSettle();
    expect(posted.last.url.path, '/api/datasources/obsidian/sync');

    // the GitHub card asks for the token value separately; it goes out as `secrets` under the env name
    await tester.dragUntilVisible(find.text('GitHub 이슈·PR').hitTestable(), list, const Offset(0, -250));
    await tester.tap(find.text('GitHub 이슈·PR'));
    await tester.pumpAndSettle();
    expect(tester.widget<TextField>(find.widgetWithText(TextField, '토큰 환경 변수 이름')).controller!.text, 'GITHUB_TOKEN');
    final tokenField = find.widgetWithText(TextField, '토큰 값 (GITHUB_TOKEN)');
    expect(tokenField, findsOneWidget);
    expect(tester.widget<TextField>(tokenField).obscureText, isTrue);
    await tester.enterText(find.widgetWithText(TextField, '저장소 *'), 'zae-park/zaevis');
    await tester.enterText(tokenField, 'ghp_secret');
    await tester.dragUntilVisible(find.widgetWithText(FilledButton, '연결').hitTestable(), list, const Offset(0, -250));
    await tester.tap(find.widgetWithText(FilledButton, '연결'));
    await tester.pumpAndSettle();
    final gh = posted.lastWhere((r) => r.url.path == '/api/datasources/github');
    final ghBody = jsonDecode(gh.body) as Map<String, dynamic>;
    expect(ghBody['secrets'], {'GITHUB_TOKEN': 'ghp_secret'});
    expect(ghBody['connector']['tokenEnv'], 'GITHUB_TOKEN');
    expect(jsonEncode(ghBody['connector']), isNot(contains('ghp_secret')));

    await tester.dragUntilVisible(find.text('연결 삭제').hitTestable(), list, const Offset(0, -250));
    await tester.tap(find.text('연결 삭제'));
    await tester.pumpAndSettle();
    expect(posted.last.method, 'DELETE');
    expect(posted.last.url.path, '/api/datasources/obsidian');
  });

  testWidgets('메모리 tab: 원본 layer lists collected files by day with citation counts; a line\'s 출처 opens its origin', (tester) async {
    tester.view.physicalSize = const Size(1200, 800);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);

    await tester.pumpWidget(ZaevisApp(desktopIntegration: false, api: _fakeApi()));
    await tester.tap(find.text('메모리').first);
    await tester.pumpAndSettle();
    expect(find.text('프로젝트 상태'), findsOneWidget); // side panel on a wide window
    expect(find.text('노트'), findsOneWidget);
    expect(find.textContaining('정리 에이전트는 고치지 못하고'), findsNothing, reason: 'the flow strip is one tap away now');
    await tester.tap(find.byIcon(Icons.info_outline));
    await tester.pumpAndSettle();
    expect(find.textContaining('정리 에이전트는 고치지 못하고'), findsOneWidget);

    // 출처 on the digest's line → its transcript
    await tester.tap(find.textContaining('출처 2026-10-09_회의'));
    await tester.pumpAndSettle();
    expect(find.text('2026-10-09_회의.txt'), findsOneWidget); // file screen title
    await tester.tap(find.byType(BackButton).last);
    await tester.pumpAndSettle();

    // fold the flow strip and the panel's steps so the day cards fit an 800px window
    await tester.tap(find.byIcon(Icons.info));
    await tester.tap(find.text('단계 숨기기'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('하루'));
    await tester.pumpAndSettle();
    expect(find.text('2026-10-06'), findsOneWidget);
    expect(find.text('색인을 다시 만듦'), findsOneWidget);
    expect(find.textContaining('내가 쓴 줄만 있습니다'), findsOneWidget);
    expect(find.text('2026-10-09'), findsOneWidget);
    expect(find.textContaining('수집한 원본에서 쓴 줄이 그 파일과 같은 하루에 있습니다'), findsOneWidget);
    expect(find.textContaining('1일은 원본에서 줄로 이어졌습니다'), findsOneWidget);
    expect(find.text('git 커밋'), findsOneWidget);
    expect(find.text('색인 누락'), findsWidgets);

    await tester.tap(find.text('원본'));
    await tester.pumpAndSettle();
    expect(find.text('2026-10-09'), findsOneWidget);
    expect(find.text('기록 1줄의 근거'), findsOneWidget); // the transcript is cited by one line
    expect(find.text('아직 정리 안 됨'), findsOneWidget); // 2026-10-08 agent sessions, cited by nothing
    expect(find.text('3개 파일 · 2일'), findsOneWidget);
    await tester.tap(find.widgetWithText(FilterChip, 'git 커밋'));
    await tester.pumpAndSettle();
    expect(find.text('1개 파일 · 1일'), findsOneWidget);
  });
}
