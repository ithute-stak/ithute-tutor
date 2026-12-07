import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:ithute_market_research/main.dart';
import 'package:ithute_market_research/research_bloc.dart';

void main() {
  for (final width in [320.0, 390.0, 768.0, 1440.0]) {
    testWidgets('public survey fits width ${width.toInt()}', (tester) async {
      tester.view.physicalSize = Size(width, 900);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      final repo = ResearchRepository(
        client: MockClient(
          (_) async => http.Response(
            '{"districts":["Leribe"],"campuses":["Hlotse"],"courses":["AI"]}',
            200,
          ),
        ),
      );
      await tester.pumpWidget(TutorApp(repository: repo));
      await tester.pumpAndSettle();
      expect(find.text('Ithute School'), findsOneWidget);
      expect(find.text('Shape your future with Ithute.'), findsOneWidget);
      expect(tester.takeException(), isNull);
    });
  }
}
