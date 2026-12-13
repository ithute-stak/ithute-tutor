import 'package:flutter/material.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:ithute_market_research/welcome.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:ithute_market_research/main.dart';
import 'package:ithute_market_research/research_bloc.dart';

void main() {
  for (final width in [320.0, 390.0, 1440.0]) {
    testWidgets('dashboard navigation at ${width.toInt()}', (tester) async {
      tester.view.physicalSize = Size(width, 900);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      SharedPreferences.setMockInitialValues({FirstVisit.preferenceKey: true});
      final requests = <String>[];
      final repo = ResearchRepository(client: MockClient((request) async {
        requests.add(request.url.path);
        if (request.url.path.endsWith('/registration/admin/applications')) {
          return http.Response('{"items":[],"counts":{},"intakes":[],"offset":0,"total":0}', 200);
        }
        return http.Response(
            request.url.path.endsWith('/summary')
                ? '{"total":5,"district":{"Maseru":5},"courses":{"AI":5}}'
                : '{"districts":[],"campuses":[],"courses":[]}',
            200);
      }));
      await tester.pumpWidget(TutorApp(repository: repo));
      await tester.pumpAndSettle();
      final appBar = tester.widget<AppBar>(find.byType(AppBar));
      expect(appBar.flexibleSpace, isA<DecoratedBox>());
      expect(Theme.of(tester.element(find.byType(AppBar))).appBarTheme.backgroundColor, ink);
      await tester.tap(find.text('Admin'));
      await tester.pumpAndSettle();
      expect(find.text('Total responses'), findsOneWidget);
      expect(find.byKey(const ValueKey('nav-administrators')), findsNothing);
      final top = find.byType(AppBar);
      final refresh = find.descendant(of: top, matching: find.byIcon(Icons.refresh_rounded));
      expect(refresh, findsOneWidget);
      expect(find.descendant(of: top, matching: find.byIcon(Icons.manage_accounts_outlined)),
          findsOneWidget);
      expect(find.text('Account / sign out'), width < 760 ? findsNothing : findsOneWidget);
      if (width >= 900) {
        final initial = requests.length;
        await tester.tap(find.byTooltip('Collapse sidebar'));
        await tester.pumpAndSettle();
        expect(find.byTooltip('Student Applications'), findsOneWidget);
        expect(find.text('Student Applications'), findsNothing);
        await tester.tap(find.byTooltip('Expand sidebar'));
        await tester.pumpAndSettle();
        expect(requests.length, initial);
      }
      expect(find.text('Download PDF'), findsNothing);
      expect(
          requests.any((p) =>
              p.endsWith('/contacts') || p.endsWith('/sites') || p.endsWith('/recommendations')),
          isFalse);
      if (width < 900) {
        await tester.tap(find.byTooltip('Open navigation'));
        await tester.pumpAndSettle();
        await tester.tap(find.text('Reports').last);
      } else {
        await tester.tap(find.text('Reports'));
      }
      await tester.pumpAndSettle();
      expect(find.text('Download PDF'), findsOneWidget);
      expect(find.text('Download XLSX'), findsOneWidget);
      expect(find.text('Total responses'), findsNothing);
      expect(requests.any((p) => p.endsWith('/applications')), isFalse);
      if (width < 900) {
        await tester.tap(find.byTooltip('Open navigation'));
        await tester.pumpAndSettle();
        await tester.ensureVisible(find.text('Student Applications').last);
        await tester.pumpAndSettle();
      }
      await tester.tap(find.text('Student Applications').last);
      await tester.pumpAndSettle();
      expect(find.text('No applications yet'), findsOneWidget);
      expect(find.text('Research district'), findsNothing);
      expect(requests.last, endsWith('/registration/admin/applications'));
      final count = requests.length;
      await tester.tap(refresh);
      await tester.pumpAndSettle();
      expect(requests.length, count + 1);
      expect(requests.last, endsWith('/registration/admin/applications'));
      expect(find.byTooltip('Refresh applications'), findsNothing);
      expect(tester.takeException(), isNull);
    });
  }
}
