"""Publish the small native command menu, including the Start entry point."""
COMMANDS=[('start','Старт — приветствие и меню'),('lesson','Начать задания'),
          ('courses','Выбрать отдел'),('stats','Мой прогресс'),
          ('plan','Учебный план'),('search','Поиск по литературе')]
COMMANDS.extend([('exam','Экзамен — 10 вопросов за 15 минут'),('profile','ФИО и должность'),('admin','Администратор — статистика участников')])

def configure_menu(api,app_url=''):
    if api.platform=='max':
        return api.call('PATCH','me/commands',payload={'commands':[{'name':name,'description':text} for name,text in COMMANDS]})
    result=api.call('POST','setMyCommands',payload={'commands':[{'command':name,'description':text} for name,text in COMMANDS]})
    if app_url:
        api.call('POST','setChatMenuButton',payload={'menu_button':{'type':'web_app','text':'Открыть','web_app':{'url':app_url}}})
    return result
