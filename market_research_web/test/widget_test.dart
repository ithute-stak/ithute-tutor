import 'package:flutter_test/flutter_test.dart';
import 'package:ithute_market_research/main.dart';
void main() {
  testWidgets('survey has public school heading', (tester) async {
    await tester.pumpWidget(const TutorApp(autoLoad: false));
    expect(find.text('Ithute School'), findsOneWidget);
    expect(find.text('Shape your future with Ithute.'), findsOneWidget);
  });
}
