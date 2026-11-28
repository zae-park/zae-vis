import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/material.dart';

import '../api.dart';
import '../l10n/l10n.dart';
import '../widgets/common.dart';

/// The web app opened from another device (server remote access, server/src/remote.ts):
/// asks for the access token once, then shows [child]. On this machine, or against a server
/// without remote access (no `/api/auth`), it shows [child] right away.
///
/// Only a browser can be on another device, so [check] defaults to the web build; elsewhere
/// (the desktop app, widget tests) the child shows at once, with no request.
class LoginGate extends StatefulWidget {
  const LoginGate({super.key, required this.api, required this.child, this.check = kIsWeb});
  final WorklogApi api;
  final Widget child;
  final bool check;

  @override
  State<LoginGate> createState() => _LoginGateState();
}

class _LoginGateState extends State<LoginGate> {
  bool? _needed; // null while checking
  final _token = TextEditingController();
  bool _busy = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    if (!widget.check) {
      _needed = false;
      return;
    }
    widget.api.authStatus().then((s) {
      if (mounted) setState(() => _needed = s.required && !s.ok);
    }, onError: (_) {
      if (mounted) setState(() => _needed = false); // an older server: nothing to sign in to
    });
  }

  @override
  void dispose() {
    _token.dispose();
    super.dispose();
  }

  Future<void> _login() async {
    final t = _token.text.trim();
    if (t.isEmpty || _busy) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await widget.api.login(t);
      if (mounted) setState(() => _needed = false);
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    if (_needed == false) return widget.child;
    if (_needed == null) return const Scaffold(body: Center(child: CircularProgressIndicator()));
    final l = context.l10n;
    return Scaffold(
      body: Center(
        child: SingleChildScrollView(
          padding: const EdgeInsets.all(16),
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 420),
            child: Panel(
              divided: false,
              padding: const EdgeInsets.all(20),
              children: [
                Text(l.loginTitle, style: Theme.of(context).textTheme.titleLarge),
                const SizedBox(height: 8),
                Text(l.loginHint),
                const SizedBox(height: 16),
                TextField(
                  key: const ValueKey('login-token'),
                  controller: _token,
                  obscureText: true,
                  autofocus: true,
                  decoration: InputDecoration(labelText: l.loginTokenLabel, errorText: _error),
                  onSubmitted: (_) => _login(),
                ),
                const SizedBox(height: 16),
                FilledButton(
                  onPressed: _busy ? null : _login,
                  child: _busy ? const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2)) : Text(l.loginButton),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}
