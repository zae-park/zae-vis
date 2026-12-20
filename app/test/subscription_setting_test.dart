import 'package:flutter_test/flutter_test.dart';
import 'package:zaevis/models.dart';

void main() {
  test('subscription mode is opt-in and survives digest status decoding', () {
    expect(DigestStatus.fromJson({}).subscriptionOnly, isFalse);
    final status = DigestStatus.fromJson({
      'setting': {'subscriptionOnly': true},
    });
    expect(status.subscriptionOnly, isTrue);
  });
}
