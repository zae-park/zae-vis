import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:zaevis/api.dart';
import 'package:zaevis/l10n/app_localizations.dart';
import 'package:zaevis/screens/login_gate.dart';

http.Response _json(Object body, [int status = 200]) =>
    http.Response.bytes(utf8.encode(jsonEncode(body)), status, headers: {'content-type': 'application/json; charset=utf-8'});

Widget _app(WorklogApi api) => MaterialApp(
      localizationsDelegates: AppLocalizations.localizationsDelegates,
      supportedLocales: AppLocalizations.supportedLocales,
      locale: const Locale('ko'),
      home: LoginGate(api: api, check: true, child: const Scaffold(body: Center(child: Text('홈 화면')))),
    );

void main() {
  testWidgets('another device signs in with the token, then sees the app', (tester) async {
    final tokens = <String>[];
    final api = WorklogApi(
      baseUrl: 'http://zv.test',
      client: MockClient((req) async {
        if (req.url.path == '/api/auth') return _json({'required': true, 'ok': false});
        if (req.url.path == '/api/login') {
          final t = (jsonDecode(req.body) as Map)['token'] as String;
          tokens.add(t);
          return t == 'right' ? _json({'ok': true}) : _json({'error': 'bad_token', 'message': '토큰이 맞지 않습니다.'}, 401);
        }
        return _json({'error': 'not_found'}, 404);
      }),
    );
    await tester.pumpWidget(_app(api));
    await tester.pumpAndSettle();
    expect(find.text('홈 화면'), findsNothing);
    expect(find.text('접속 토큰'), findsOneWidget);

    await tester.enterText(find.byKey(const ValueKey('login-token')), 'wrong');
    await tester.tap(find.text('로그인'));
    await tester.pumpAndSettle();
    expect(find.text('토큰이 맞지 않습니다.'), findsOneWidget);

    await tester.enterText(find.byKey(const ValueKey('login-token')), ' right ');
    await tester.tap(find.text('로그인'));
    await tester.pumpAndSettle();
    expect(find.text('홈 화면'), findsOneWidget);
    expect(tokens, ['wrong', 'right']);
  });

  testWidgets('on this machine, or with an older server, the app shows at once', (tester) async {
    for (final reply in [_json({'required': false, 'ok': true}), _json({'error': 'not_found'}, 404)]) {
      final api = WorklogApi(baseUrl: 'http://zv.test', client: MockClient((req) async => reply));
      await tester.pumpWidget(const SizedBox()); // a fresh LoginGate each round
      await tester.pumpWidget(_app(api));
      await tester.pumpAndSettle();
      expect(find.text('홈 화면'), findsOneWidget);
      expect(find.text('접속 토큰'), findsNothing);
    }
  });

  testWidgets('outside a browser there is nothing to check: no request, the app at once', (tester) async {
    var calls = 0;
    final api = WorklogApi(baseUrl: 'http://zv.test', client: MockClient((req) async {
      calls++;
      return _json({'required': true, 'ok': false});
    }));
    await tester.pumpWidget(MaterialApp(home: LoginGate(api: api, child: const Text('홈 화면'))));
    expect(find.text('홈 화면'), findsOneWidget, reason: 'the first frame, no spinner');
    expect(calls, 0);
  });
}
