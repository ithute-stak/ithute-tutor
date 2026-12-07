import 'dart:convert';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:ithute_market_research/research_bloc.dart';

void main() {
  late ResearchRepository repository;
  late ResearchBloc bloc;
  late int submissions;
  setUp(() {
    submissions = 0;
    repository = ResearchRepository(
      client: MockClient((r) async {
        if (r.method == 'POST') {
          submissions++;
          final body = jsonDecode(r.body) as Map;
          expect(body['campus'], 'Not applicable');
          return http.Response('{"reference":"test-reference"}', 201);
        }
        return http.Response(
          '{"districts":["Leribe"],"courses":["AI"],"campuses":["Hlotse"]}',
          200,
        );
      }),
    );
    bloc = ResearchBloc(repository);
  });
  tearDown(() async {
    await bloc.close();
    repository.close();
  });
  Future<void> send(ResearchEvent event) async {
    bloc.add(event);
    await Future<void>.delayed(const Duration(milliseconds: 10));
  }

  test('loads options and prevents incomplete navigation', () async {
    await send(const SurveyStarted());
    expect(bloc.state.status, ResearchStatus.ready);
    await send(const StepChanged(1));
    expect(bloc.state.step, 0);
    expect(bloc.state.error, isNotNull);
  });
  test(
    'retains answers, clears irrelevant campus and completes one submission',
    () async {
      await send(const SurveyStarted());
      for (final e in [
        const AnswerChanged('district', 'Leribe'),
        const AnswerChanged('town', 'Hlotse'),
        const AnswerChanged('mode', 'physical'),
        const AnswerChanged('campus', 'Hlotse'),
        const AnswerChanged('mode', 'online'),
        const StepChanged(1),
        const CourseToggled('AI'),
        const StepChanged(2),
        const AnswerChanged('budget', 'under200'),
        const AnswerChanged('schedule', 'weekend'),
        const AnswerChanged('device', 'phone'),
        const AnswerChanged('internet', 'limited'),
        const AnswerChanged('readiness', 'ready'),
        const ConsentChanged(true),
      ]) {
        await send(e);
      }
      expect(bloc.state.answers.containsKey('campus'), false);
      await send(const StepChanged(1));
      expect(bloc.state.courses, {'AI'});
      await send(const StepChanged(2));
      bloc.add(const SurveySubmitted());
      bloc.add(const SurveySubmitted());
      await Future<void>.delayed(const Duration(milliseconds: 50));
      expect(bloc.state.status, ResearchStatus.success);
      expect(submissions, 1);
    },
  );
}
