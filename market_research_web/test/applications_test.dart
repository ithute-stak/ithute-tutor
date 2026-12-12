import 'dart:async';
import 'dart:convert';
import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:ithute_market_research/core/theme/ithute_theme.dart';
import 'package:ithute_market_research/features/applications/application_data.dart';
import 'package:ithute_market_research/features/applications/applications_page.dart';
import 'package:ithute_market_research/features/applications/review_dialog.dart';
import 'package:ithute_market_research/research_bloc.dart';

const person = {
  'id': '291ac414-dc24-44cd-8a99-e14cfe9bdc1d',
  'intake_id': 'intake-1',
  'first_name': 'Kea',
  'last_name': 'Test',
  'course': 'Programming',
  'intake': 'Autumn',
  'status': 'submitted',
  'revision': 0,
  'created_at': '2026-12-12T10:00:00Z',
};
Json page({String status = 'submitted'}) => {
      'items': [
        {...person, 'status': status},
      ],
      'offset': 0,
      'total': 1,
      'counts': {status: 1},
      'intakes': [
        {
          'id': 'intake-1',
          'label': 'Autumn',
          'course': 'Programming',
          'capacity': 10,
          'accepted': 0,
        },
      ],
    };

http.Response ok(Json json) =>
    http.Response(jsonEncode(json), 200, headers: {'content-type': 'application/json'});

void main() {
  test('a delayed search cannot overwrite the newest filter', () async {
    final delayed = Completer<http.Response>();
    final repo = ResearchRepository(
      client: MockClient((request) async {
        if (request.url.queryParameters['q'] == 'first') return delayed.future;
        return ok(page(status: 'accepted'));
      }),
    );
    final bloc = ApplicationsBloc(ApplicationApi(repo));
    final ready = bloc.stream.firstWhere((s) => !s.loading && s.term == 'second');
    bloc.add(const QueueFiltered(search: 'first'));
    bloc.add(const QueueFiltered(search: 'second'));
    await ready;
    delayed.complete(ok(page()));
    await bloc.close();
    expect(bloc.state.page!.items.first.status, ApplicationStatus.accepted);
    repo.close();
  });

  for (final width in [320.0, 390.0, 900.0, 1440.0]) {
    testWidgets(
      'review and desktop-only actions at $width',
      (tester) async {
        tester.view.physicalSize = Size(width, 900);
        tester.view.devicePixelRatio = 1;
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);
        final decisions = <Json>[];
        final repo = ResearchRepository(
          client: MockClient((req) async {
            if (req.method == 'POST') {
              expect(req.url.path, endsWith("/${person['id']}/decision"));
              decisions.add(jsonDecode(req.body) as Json);
              return ok({'status': 'accepted', 'revision': 1});
            }
            if (req.url.path.endsWith('/applications'))
              return ok(page(status: decisions.isEmpty ? 'submitted' : 'accepted'));
            return ok({
              ...person,
              'phone': '+26650000001',
              'consent': true,
              'adult': true,
              'consent_version': 'v1',
              'tuition_maloti': '300.00',
              'capacity': 10,
              'accepted': 9,
              'history': [],
              'actions': ['accepted', 'rejected', 'waitlisted'],
            });
          }),
        );
        addTearDown(repo.close);
        await tester.pumpWidget(
          RepositoryProvider.value(
            value: repo,
            child: MaterialApp(
              theme: buildIthuteTheme(),
              home: Scaffold(
                body: SingleChildScrollView(
                  child: Padding(
                    padding: const EdgeInsets.all(14),
                    child: ApplicationsPage(openIntakes: () {}),
                  ),
                ),
              ),
            ),
          ),
        );
        await tester.pumpAndSettle();
        expect(find.text('Kea Test'), findsOneWidget);
        await tester.ensureVisible(find.text('Kea Test'));
        await tester.tap(find.text('Kea Test'));
        await tester.pumpAndSettle();
        expect(find.text('9 of 10 places filled'), findsOneWidget);
        expect(find.text('Decision history'), findsOneWidget);
        if (width < 900) {
          expect(find.text('Save decision'), findsNothing);
          expect(find.textContaining('Read-only'), findsOneWidget);
        } else {
          final choices = find.byType(DropdownButtonFormField<ApplicationStatus>);
          await tester.ensureVisible(choices);
          await tester.tap(choices);
          await tester.pumpAndSettle();
          await tester.tap(find.text('Accept').last);
          await tester.pumpAndSettle();
          await tester.ensureVisible(find.text('Save decision'));
          await tester.tap(find.text('Save decision'));
          await tester.pumpAndSettle();
          expect(decisions, isEmpty);
          await tester.tap(find.text('Confirm'));
          await tester.pumpAndSettle();
          expect(decisions, [
            {'revision': 0, 'status': 'accepted', 'note': ''},
          ]);
          expect(find.byType(ReviewDialog), findsNothing);
          expect(find.text('Accepted'), findsOneWidget);
        }
        expect(tester.takeException(), isNull);
      },
      variant: TargetPlatformVariant.only(TargetPlatform.linux),
    );
  }
}
