import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:zaevis/models.dart';
import 'package:zaevis/screens/search_screen.dart';
import 'package:zaevis/shortcuts.dart';
import 'package:zaevis/widgets/markdown_view.dart';

void main() {
  test('TokenizerStatus labels and IndexStatus hides the raw Kiwi warning', () {
    final off = TokenizerStatus.fromJson({'active': 'whitespace', 'needsReindex': false, 'kiwi': {'installed': false, 'asset': 'kiwi_mac_arm64_v0.24.1.tgz', 'downloadMb': 129}});
    expect(off.morphemes, isFalse);
    expect(off.kiwi.installable, isTrue);
    expect(off.label, contains('공백 기준'));
    final owed = TokenizerStatus.fromJson({'active': 'whitespace', 'needsReindex': true, 'kiwi': {'installed': true, 'source': 'zaevis', 'version': '0.24.1'}});
    expect(owed.label, contains('처음부터 다시 색인'));
    final on = TokenizerStatus.fromJson({'active': 'multilingual', 'needsReindex': false, 'kiwi': {'installed': true, 'source': 'env', 'asset': null}});
    expect(on.morphemes, isTrue);
    expect(on.kiwi.installable, isFalse);
    expect(on.label, contains('형태소 분석 (Kiwi)'));
    final s = IndexStatus.fromJson({
      'refreshing': false,
      'autorag': {'state': 'success', 'diagnostics': [
        {'code': 'lexical-tokenizer-unavailable', 'message': 'needs the Kiwi native library'},
        {'code': 'fsearch-binary-missing', 'message': 'fsearch-cli is not installed'},
      ]},
      'tokenizer': {'active': 'whitespace', 'needsReindex': false, 'kiwi': {'installed': false}},
    });
    expect(s.messages, ['fsearch-cli is not installed']);
    expect(s.tokenizer?.active, 'whitespace');
  });

  test('LogEntry.fromJson', () {
    final e = LogEntry.fromJson({
      'date': '10-08',
      'projects': ['notes'],
      'tags': ['done'],
      'text': '기록 정리',
      'source': 'git notes a1b2c3d',
      'author': 'claude',
    });
    expect(e.byClaude, isTrue);
    expect(e.projects, ['notes']);
    expect(e.source, 'git notes a1b2c3d');
  });

  test('SearchResult error and hits', () {
    final err = SearchResult.fromJson({
      'ok': false,
      'hits': <Object>[],
      'error': {'code': 'index-not-ready', 'message': 'refresh'},
    });
    expect(err.needsRefresh, isTrue);

    final ok = SearchResult.fromJson({
      'ok': true,
      'hits': [
        {'number': 1, 'title': 'T', 'path': 'log/2026-10.md', 'snippet': 's', 'score': 0.5},
      ],
    });
    expect(ok.hits.single.score, 0.5);
  });

  test('SearchHit reads context and weak flag', () {
    final h = SearchHit.fromJson({
      'number': 1, 'title': 't', 'path': 'sources/git/2026-10-26.md', 'snippet': 's', 'score': 1, 'weak': false,
      'context': {'kind': 'git', 'sourceLabel': 'git 커밋', 'date': '2026-10-26', 'section': 'zaevis', 'author': '박재', 'matched': ['dmg']},
    });
    expect(h.context!.labels, ['2026-10-26', 'git 커밋', 'zaevis', '박재']);
    expect(h.context!.matched, ['dmg']);
    expect(h.weak, isFalse);
    final old = SearchHit.fromJson({'number': 2, 'title': 't', 'path': 'p', 'snippet': 's'});
    expect(old.context, isNull);
    expect(old.weak, isFalse);
  });

  test('IndexStatus reads diagnostics and refresh errors', () {
    final s = IndexStatus.fromJson({
      'refreshing': false,
      'lastRefresh': {'ok': false, 'error': 'boom'},
      'autorag': {
        'state': 'failed',
        'stale': true,
        'diagnostics': [
          {'message': 'embedding unavailable'},
        ],
      },
    });
    expect(s.lastError, 'boom');
    expect(s.messages, ['embedding unavailable']);
    expect(s.embedding, isNull);

    final e = IndexStatus.fromJson({
      'refreshing': false,
      'autorag': {'state': 'success'},
      'embedding': {'enabled': true, 'state': 'ready', 'available': true, 'model': 'Qwen/Qwen3-Embedding-0.6B', 'device': 'metal'},
    }).embedding!;
    expect(e.state, 'ready');
    expect(e.label, contains('Qwen/Qwen3-Embedding-0.6B'));
    expect(EmbeddingStatus.fromJson({'enabled': false, 'state': 'off'}).label, contains('키워드'));
    expect(AppSettings.fromJson({'dailyAt': '18:30'}).localEmbedding, isTrue);
    // Windows sign-in server: off and hidden unless the server offers it
    expect(AppSettings.fromJson({'dailyAt': '18:30'}).startAtLoginSupported, isFalse);
    final login = AppSettings.fromJson({'dailyAt': '18:30', 'startAtLogin': {'enabled': true, 'supported': true}});
    expect([login.startAtLogin, login.startAtLoginSupported], [true, true]);
    expect(AppSettings.fromJson({'dailyAt': '18:30', 'localEmbedding': false}).localEmbedding, isFalse);
    final r = AppSettings.fromJson({'dailyAt': '18:30', 'rerank': {'enabled': true, 'hasKey': true, 'keyHint': '9999', 'model': 'm', 'external': 'OpenRouter'}}).rerank!;
    expect(r.active, isTrue);
    expect(r.keyHint, '9999');
    expect(AppSettings.fromJson({'dailyAt': '18:30'}).rerank, isNull);
    expect(s.stale, isTrue);
  });

  test('parseBlocks handles headings, lists, tasks and code', () {
    final blocks = parseBlocks('# T\n\n## 현재 상태\n문장 하나\n이어짐\n\n- a\n  - b\n- [x] done\n1. one\n```\ncode\n```\n');
    expect(blocks.map((b) => b.kind).toList(), [
      BlockKind.heading,
      BlockKind.heading,
      BlockKind.paragraph,
      BlockKind.bullet,
      BlockKind.bullet,
      BlockKind.task,
      BlockKind.numbered,
      BlockKind.code,
    ]);
    expect(blocks[2].text, '문장 하나 이어짐');
    expect(blocks[4].level, 1);
    expect(blocks[5].checked, isTrue);
  });

  test('parseInline finds bold, italic, code, math, links and tags', () {
    final spans = parseInline('**굵게** *기울임* `x` \$E = mc^2\$ [[notes]] #done 끝');
    expect(spans.where((s) => s.kind != InlineKind.text).map((s) => s.kind).toList(),
        [InlineKind.bold, InlineKind.italic, InlineKind.code, InlineKind.math, InlineKind.link, InlineKind.tag]);
    expect(spans.firstWhere((s) => s.kind == InlineKind.link).text, 'notes');
    expect(spans.firstWhere((s) => s.kind == InlineKind.math).text, 'E = mc^2');
    // a lone asterisk inside a word is not italic, and a price is not math
    expect(parseInline('a*b and 5*3').every((s) => s.kind == InlineKind.text), isTrue);
    expect(parseInline(r'$5 and $7 later').any((s) => s.kind == InlineKind.math), isFalse);
    expect(parseInline(r'넓이 $\pi r^2$ 로').firstWhere((s) => s.kind == InlineKind.math).text, r'\pi r^2');
  });

  test('highlightSpans marks query terms case-insensitively', () {
    const mark = TextStyle(fontWeight: FontWeight.w700);
    final spans = highlightSpans('DMG 빌드와 dmg 서명', ['dmg'], mark);
    expect(spans.map((s) => s.text).toList(), ['DMG', ' 빌드와 ', 'dmg', ' 서명']);
    expect(spans[0].style?.fontWeight, FontWeight.w700);
    expect(spans[1].style?.fontWeight, isNull);
    expect(highlightSpans('그대로', const [], mark).single.text, '그대로');
  });

  test('SearchPeriod.accepts: daily and monthly dates, undated hits only in 전체', () {
    final now = DateTime(2026, 10, 27);
    expect(SearchPeriod.all.accepts(null, now), isTrue);
    expect(SearchPeriod.week.accepts(null, now), isFalse);
    expect(SearchPeriod.week.accepts('2026-10-21', now), isTrue);
    expect(SearchPeriod.week.accepts('2026-10-19', now), isFalse);
    expect(SearchPeriod.month.accepts('2026-10-01', now), isTrue);
    expect(SearchPeriod.month.accepts('2026-09-20', now), isFalse);
    expect(SearchPeriod.week.accepts('2026-10', now), isTrue); // a month file counts by its last day
    expect(SearchPeriod.thisMonth.accepts('2026-10-03', now), isTrue);
    expect(SearchPeriod.thisMonth.accepts('2026-09-30', now), isFalse);
  });

  test('HotkeySpec parses, rejects bare keys and labels for the platform', () {
    expect(HotkeySpec.isValid('meta+shift+space'), isTrue);
    expect(HotkeySpec.isValid('control+alt+f5'), isTrue);
    expect(HotkeySpec.isValid('space'), isFalse); // no modifier
    expect(HotkeySpec.isValid('meta+meta+k'), isFalse);
    expect(HotkeySpec.isValid('meta+emoji'), isFalse);
    expect(HotkeySpec.parse('meta+shift+space')!.modifiers.length, 2);
    expect(HotkeySpec.label('meta+shift+space'), AppShortcuts.nativeMenu ? '⌘⇧Space' : 'Win+Shift+Space');
    expect(HotkeySpec.label(''), HotkeySpec.label(HotkeySpec.platformDefault));
  });

  test('IndexProgress maps AutoRAG phases to one bar', () {
    expect(IndexProgress.fromJson({'phase': 'parsed', 'sourceFiles': {'total': 10}, 'parsedCounts': {'scanned': 5}}).fraction, closeTo(0.3, 1e-9));
    expect(IndexProgress.fromJson({'phase': 'parsed'}).fraction, isNull);
    expect(IndexProgress.fromJson({'phase': 'minsync', 'sourceFiles': {'total': 10}, 'minsync': {'synced': 10}}).fraction, closeTo(0.9, 1e-9));
    expect(IndexProgress.fromJson({'phase': 'finalizing'}).fraction, closeTo(1.0, 1e-9));
    expect(IndexProgress.fromJson({'phase': 'minsync', 'minsync': {'synced': 7}}).label, '임베딩·색인 중 7개');
  });

  test('AskResult carries handed-over files and who routed the line', () {
    final r = AskResult.fromJson({
      'q': '회의록 받을래', 'answer': '', 'sources': <Object>[], 'agent': 'jev', 'ms': 300,
      'files': [{'path': 'inbox/transcripts/2026-11-02_1703_녹음.txt', 'name': '2026-11-02_1703_녹음.txt', 'bytes': 2048, 'date': '2026-11-02', 'kind': '전사본'}],
      'route': {'by': 'jev', 'intent': 'files'},
    });
    expect(r.files.single.kind, '전사본');
    expect(r.route, 'files');
    expect(r.routedBy, 'jev');
    expect(AskResult.fromJson({'q': 'x', 'answer': 'y'}).files, isEmpty);
  });

  test('knowledgeNext: a waiting review first, then collection trouble, then the digest, then reports', () {
    KnowledgeStatus k({List<Object> review = const [], bool? ok = true, int days = 10, int transcripts = 0, int sourceDays = 0, String? agent = 'claude', int logLines = 5, bool weekly = false, bool running = false, bool daily = true}) =>
        KnowledgeStatus.fromJson({
          'collect': {'days': days, 'ok': ok},
          'waiting': {'transcripts': transcripts, 'sessions': 0, 'sourceDays': sourceDays},
          'review': review,
          'knowledge': {'logLines': logLines, 'projects': 1, 'summaries': 0},
          'reports': {'weekly': {'enabled': weekly}},
          'digest': {'running': running, 'agent': agent, 'daily': daily},
        });
    final pending = [{'id': 'p', 'status': 'pending', 'lines': 126, 'projects': 9}];
    expect(knowledgeNext(k(running: true, review: pending)), KnowledgeNext.digestRunning);
    expect(knowledgeNext(k(review: pending, ok: false)), KnowledgeNext.review, reason: 'the work is done; it only waits for a click');
    expect(knowledgeNext(k(review: pending)).name, 'review');
    expect(k(review: pending).reviewLines, 126);
    expect(knowledgeNext(k(ok: false)), KnowledgeNext.collectFailed);
    expect(knowledgeNext(k(days: 0)), KnowledgeNext.nothingCollected);
    expect(knowledgeNext(k(sourceDays: 14, agent: null)), KnowledgeNext.noAgent);
    expect(knowledgeNext(k(sourceDays: 14)), KnowledgeNext.digest);
    expect(knowledgeNext(k(transcripts: 1)), KnowledgeNext.digest, reason: 'a transcript waits even when sources are fresh');
    expect(knowledgeNext(k(sourceDays: 1)), KnowledgeNext.reports, reason: "today's collection is digested in the evening");
    expect(knowledgeNext(k(sourceDays: 2)), KnowledgeNext.digest, reason: 'the daily digest fell two days behind');
    expect(knowledgeNext(k(sourceDays: 2, daily: false)), KnowledgeNext.reports, reason: 'weekly only: two days is not worth a digest yet');
    expect(knowledgeNext(k(weekly: true)), KnowledgeNext.allSet);
  });
}
