import 'package:flutter/material.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:ithute_market_research/welcome.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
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
      SharedPreferences.setMockInitialValues({FirstVisit.preferenceKey: true});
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
      expect(find.text('Ithute Tutor', findRichText: true), findsOneWidget);
      expect(find.text('Shape your future with Ithute.'), findsOneWidget);
      expect(tester.takeException(), isNull);
      final bloc = tester.element(find.byType(SurveyPanel)).read<ResearchBloc>();
      bloc.add(const AnswerChanged('district', 'Leribe'));
      bloc.add(const AnswerChanged('town', 'Hlotse'));
      bloc.add(const AnswerChanged('mode', 'online'));
      await tester.pumpAndSettle();
      bloc.add(const StepChanged(1));
      await tester.pumpAndSettle();
      expect(find.byType(HeroPanel), findsNothing);
      await tester.ensureVisible(find.text('AI'));
      await tester.tap(find.text('AI'));
      await tester.pumpAndSettle();
      expect(find.text('How artificial intelligence works'), findsOneWidget);
      await tester.ensureVisible(find.text('Reject course'));
      await tester.tap(find.text('Reject course'));
      await tester.pumpAndSettle();
      expect(bloc.state.courses, isEmpty);
      await tester.ensureVisible(find.text('AI'));
      await tester.tap(find.text('AI'));
      await tester.pumpAndSettle();
      await tester.ensureVisible(find.text('Accept course'));
      await tester.tap(find.text('Accept course'));
      await tester.pumpAndSettle();
      expect(bloc.state.courses, contains('AI'));
      bloc.add(const StepChanged(2));
      await tester.pumpAndSettle();
      expect(find.byType(HeroPanel), findsNothing);
      bloc.add(const StepChanged(1));
      await tester.pumpAndSettle();
      bloc.add(const StepChanged(0));
      await tester.pumpAndSettle();
      expect(find.byType(HeroPanel), findsOneWidget);
      expect(bloc.state.courses, contains('AI'));
      expect(tester.takeException(), isNull);
    });
  }
}
