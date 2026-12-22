import 'features/school/school_page.dart';
import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
import 'research_bloc.dart';
import 'features/dashboard/dashboard_bloc.dart';
import 'welcome.dart';
import 'registration.dart';
import 'core/theme/ithute_theme.dart';
import 'features/research/research_page.dart';

export 'core/theme/ithute_theme.dart';
export 'features/research/research_page.dart';
export 'features/research/hero_panel.dart';
export 'features/research/survey_panel.dart';
export 'features/dashboard/dashboard_page.dart';
export 'shared/widgets/ranking_card.dart';

void main() => runApp(Uri.base.queryParameters['view'] == 'school' ? const SchoolApp() : const TutorApp());

class TutorApp extends StatelessWidget {
  const TutorApp({super.key, this.autoLoad = true, this.repository});
  final bool autoLoad;
  final ResearchRepository? repository;
  @override
  Widget build(BuildContext context) => RepositoryProvider<ResearchRepository>(
        create: (_) => repository ?? ResearchRepository(),
        dispose: (repo) => repo.close(),
        child: MultiBlocProvider(
          providers: [
            BlocProvider(
              create: (context) {
                final bloc = ResearchBloc(context.read<ResearchRepository>());
                if (autoLoad) bloc.add(const SurveyStarted());
                return bloc;
              },
            ),
            BlocProvider(
              create: (context) {
                final bloc = DashboardBloc(context.read<ResearchRepository>());
                if (Uri.base.queryParameters['view'] == 'admin')
                  bloc.add(const DashboardOpened());
                return bloc;
              },
            ),
          ],
          child: MaterialApp(
            debugShowCheckedModeBanner: false,
            title: 'Ithute Tutor',
            theme: buildIthuteTheme(),
            home: Uri.base.queryParameters['view'] == 'registration'
                ? const RegistrationPage()
                : Uri.base.queryParameters['view'] == 'admin'
                    ? const ResearchPage()
                    : const FirstVisit(child: ResearchPage()),
          ),
        ),
      );
}
