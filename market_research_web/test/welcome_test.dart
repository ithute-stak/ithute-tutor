import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:ithute_market_research/welcome.dart';

void main() {
  for (final width in [320.0, 390.0, 1440.0]) {
    testWidgets('welcome flow at $width', (tester) async {
      tester.view.physicalSize = Size(width, 850);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      SharedPreferences.setMockInitialValues({});
      const app = MaterialApp(home: FirstVisit(child: Scaffold(body: Text('Survey ready'))));
      await tester.pumpWidget(app);
      await tester.pumpAndSettle();
      expect(find.text('Your future starts here.'), findsOneWidget);
      await tester.ensureVisible(find.text('Next'));
      await tester.tap(find.text('Next'));
      await tester.pumpAndSettle();
      expect(find.text('Find your next skill.'), findsOneWidget);
      await tester.ensureVisible(find.text('Next'));
      await tester.tap(find.text('Next'));
      await tester.pumpAndSettle();
      expect(find.text('Help us come closer.'), findsOneWidget);
      await tester.ensureVisible(find.text('Back'));
      await tester.tap(find.text('Back'));
      await tester.pumpAndSettle();
      expect(find.text('Find your next skill.'), findsOneWidget);
      await tester.ensureVisible(find.text('Next'));
      await tester.tap(find.text('Next'));
      await tester.pumpAndSettle();
      await tester.ensureVisible(find.text('Start survey'));
      await tester.tap(find.text('Start survey'));
      await tester.pumpAndSettle();
      expect(find.text('Survey ready'), findsOneWidget);
      expect((await SharedPreferences.getInstance()).getBool(FirstVisit.preferenceKey), true);
      await tester.pumpWidget(const SizedBox());
      await tester.pumpWidget(app);
      await tester.pumpAndSettle();
      expect(find.text('Survey ready'), findsOneWidget);
      expect(tester.takeException(), isNull);
    });
  }
  testWidgets('skip welcome', (tester) async {
    SharedPreferences.setMockInitialValues({});
    await tester.pumpWidget(const MaterialApp(home: FirstVisit(child: Text('Survey ready'))));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Skip'));
    await tester.pumpAndSettle();
    expect(find.text('Survey ready'), findsOneWidget);
  });
}
