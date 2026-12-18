import re

import defusedxml.ElementTree as ET

from .question import Question
from helpers import CustomEncoder, Lexer, Status
import jsonpickle
from itertools import product

LIST_SEPARATORS = re.compile(r'[\s,]+')


class XMLTask(object) :
    def __init__(self, xml_source=None) :
        """xml_source is a filename or a binary file-like object."""
        self.notes = {} # kind -> {detail: None}; tolerated problems, reported to the admin
        self.reader = ET.parse(xml_source)
        self.root = self.reader.getroot()
        if self.root.tag != 'xml':
            raise ValueError("Survey root element must be <xml>.")
        self.modules = self.root.find('modules')
        self.tasks = self.root.find('tasks')
        self.hits = self.root.find('hits')
        self.documents = self.root.find('documents')
        self.docs = self.get_documents()
        self.sets = self.root.find('sets')
        if self.modules is None or self.tasks is None or self.hits is None:
            raise ValueError("Survey needs <modules>, <tasks> and <hits> sections.")

    def note(self, kind, detail):
        self.notes.setdefault(kind, {})[detail] = None

    def note_lines(self, examples=3):
        lines = []
        for kind, details in self.notes.items():
            details = list(details)
            shown = ', '.join(details[:examples]) + (', ...' if len(details) > examples else '')
            lines.append('%s (%d: %s)' % (kind, len(details), shown))
        return lines

    def split_list(self, text, where):
        """Splits a list of ids; spaces, line breaks and commas all separate entries."""
        if text is None:
            return []
        if ',' in text:
            self.note('lists separated by commas (read as spaces)', where)
        return [x for x in LIST_SEPARATORS.split(text.strip()) if x]

    @staticmethod
    def required_text(element, tag, where):
        child = element.find(tag)
        if child is None or child.text is None or not child.text.strip():
            raise ValueError("%s has no <%s>." % (where, tag))
        return child.text

    def unique(self, items, key, label):
        """Drops identical repeated definitions; rejects conflicting ones."""
        seen = {}
        for item in items:
            previous = seen.get(item[key])
            if previous is None:
                seen[item[key]] = item
                yield item
            elif previous == item:
                self.note('%ss defined more than once (identical copies ignored)' % label, item[key])
            else:
                raise ValueError("%s %s is defined more than once with different content." % (label[0].upper() + label[1:], item[key]))

    def get_iterator(self,obj):
        #check if there is an iterator
        dimensions=[[{}]]
        iterator=obj.find('iterator')
        if iterator !=None:
            dimensions=[]
            for dimension in iterator.find('dimensions').iter('dimension'):
                singleDimension=[]
                dimName=dimension.find('name').text
                for instance in dimension.find('instances').iter('instance'):
                    singleInstance={}
                    for kvpair in instance.find('kvpairs').iter('kvpair'):
                        key=kvpair.find('key').text
                        value=kvpair.find('value').text
                        singleInstance["{"+dimName+":"+key+"}"]=value
                    singleDimension.append(singleInstance)
                dimensions.append(singleDimension)
        return dimensions

    def get_modules(self):
        def get_help_text(ent) :
            ment = ent.find('helptext')
            return ment.text if ment != None else None
        encounteredModuleNames=set()
        for module in self.modules.iter('module'):
            #check if there is an iterator
            mDimensions=self.get_iterator(module)
            #now iterate over the product of all dimensions
            for D in product(*mDimensions):
                modName=self.required_text(module, 'name', 'A module')
                if module.find('header') is None:
                    raise ValueError("Module "+modName+" has no <header>.")
                modHeader=module.find('header').text
                for instance in D:
                    for key in instance:
                        modName=modName.replace(key,instance[key])
                        if modHeader is not None:
                            modHeader=modHeader.replace(key,instance[key])
                modContentUpdate=None
                if module.find('contentUpdate') != None:
                  modContentUpdate=module.find('contentUpdate').text
                  for instance in D:
                      for key in instance:
                        modContentUpdate=modContentUpdate.replace(key,instance[key])
                isomorphicModule=None
                if module.find('isomorphicmodule') != None:
                    isomorphicModule=module.find('isomorphicmodule').text
                    for instance in D:
                      for key in instance:
                        isomorphicModule=isomorphicModule.replace(key,instance[key])
                if modName in encounteredModuleNames:
                    raise Exception("Module "+modName+" is defined more than once.")
                encounteredModuleNames.add(modName)
                module_out = {'header' : modHeader,
                          'name' : modName,
                          'contentUpdate' : modContentUpdate,
                          'isomorphicModule' : isomorphicModule,
                          'questions' : []}
                encounteredVarNames=set()
                if module.find('questions') is None:
                    raise ValueError("Module "+modName+" has no <questions>.")
                for question in module.find('questions').iter('question'):
                    #check if there is an iterator
                    dimensions=self.get_iterator(question)
                    #now iterate over the product of all dimensions
                    for D in product(*dimensions):
                        varname=self.required_text(question, 'varname', 'A question in module '+modName)
                        for instance in D:
                            for key in instance:
                                varname=varname.replace(key,instance[key])
                        #now do the question
                        if varname in encounteredVarNames:
                            raise Exception("Variable "+varname+" in module "+module.find('name').text+" is defined more than once.")
                        encounteredVarNames.add(varname)
                        where = 'Question '+varname+' in module '+modName
                        lexedCondition=None
                        if question.find('condition') != None:
                            conditionStr=self.required_text(question, 'condition', where)
                            for instance in D:
                                for key in instance:
                                    conditionStr=conditionStr.replace(key,instance[key])
                            lex = Lexer()
                            status = Status()
                            if not lex.can_import(conditionStr, status):
                                raise Exception(status.error)
                            lexedCondition=jsonpickle.encode(lex)
                        if question.find('questiontext') is None:
                            raise ValueError(where+" has no <questiontext>.")
                        questionText=question.find('questiontext').text
                        for instance in D:
                            for key in instance:
                                if questionText is not None:
                                    questionText=questionText.replace(key,instance[key])
                        helpText=get_help_text(question)
                        if helpText!=None:
                            for instance in D:
                                for key in instance:
                                    helpText=helpText.replace(key,instance[key])
                        options=self.get_options(question)
                        if options!=None:
                            for i in options:
                                for instance in D:
                                    for key in instance:
                                        if type(options[i]) is not list:
                                            options[i]=options[i].replace(key,instance[key])
                        valuetype=self.required_text(question, 'valuetype', where).strip()
                        content=question.find('content')
                        if valuetype=='categorical' and (content is None or content.find('categories') is None):
                            raise ValueError(where+" is categorical but has no <content><categories>.")
                        module_out['questions'].append({'varname' : varname,
                                                'condition' : lexedCondition,
                                                'questiontext' : questionText,
                                                'helptext' : helpText,
                                                'bonus' : question.find('bonus').text if question.find('bonus') != None else None,
                                                'bonuspoints' : float(question.find('bonuspoints').text) if question.find('bonuspoints') != None else 1.0,
                                                'valuetype' : valuetype,
                                                'options' : options,
                                                'content' : Question.parse_content_from_xml(valuetype, content)})
                yield module_out

    def get_options(self, qelt) :
        opts = {}
        optelt = qelt.find('options')
        if optelt is None : return {}
        for child in optelt :
            if child.tag.endswith("s") :
                opts.setdefault(child.tag, []).append(child.text)
            else :
                opts[child.tag] = child.text
        return opts
    def get_tasks(self):
        return self.unique(self._get_tasks(), 'taskid', 'task')
    def _get_tasks(self):
        for task in self.tasks.iter('task'):
            taskid = self.required_text(task, 'taskid', 'A task').strip()
            where = 'Task ' + taskid
            if task.find('content') is None:
                raise ValueError(where + " has no <content>.")
            # the content is either the name of a document or the content itself
            content = (task.find('content').text or '').strip()
            content = self.docs.get(content, content)
            isomorphicTask=None
            if task.find('isomorphictask') != None:
                isomorphicTask=(task.find('isomorphictask').text or '').strip() or None
            modules = self.split_list(self.required_text(task, 'modules', where), where)
            yield {'content' : content,
                   'taskid' : taskid,
                   'isomorphicTask': isomorphicTask,
                   'modules' : modules}
    def get_hits(self):
        return self.unique(self._get_hits(), 'hitid', 'HIT')
    def _get_hits(self):
        for hit in self.hits.iter('hit'):
            hitid = self.required_text(hit, 'hitid', 'A HIT').strip()
            where = 'HIT ' + hitid
            tasks = self.split_list(self.required_text(hit, 'tasks', where), where)
            exclusions = self.split_list(hit.find('exclusions').text, where) if hit.find('exclusions') is not None else []
            taskConditionList=[None] * len(tasks)
            taskconditions=hit.find('taskconditions')
            if taskconditions!=None:
                for taskcondition in taskconditions.iter('taskcondition'):
                    subtaskids = self.split_list(self.required_text(taskcondition, 'taskid', 'A taskcondition of '+where), where)
                    conditionStr=self.required_text(taskcondition, 'condition', 'A taskcondition of '+where)
                    for subtaskid in subtaskids:
                        if subtaskid not in tasks:
                            self.note('task conditions for tasks that are not part of the HIT (ignored)', where+': '+subtaskid)
                        for i,taskid in enumerate(tasks):
                            if taskid==subtaskid:
                                if taskConditionList[i]==None:
                                    taskConditionList[i]=[]
                                taskConditionList[i].append("("+conditionStr+")")
                for i,tc in enumerate(taskConditionList):
                    if tc!=None:
                        lex = Lexer()
                        status = Status()
                        if not(lex.can_import("&".join(tc), status)):
                            raise ValueError(where+": "+status.error)
                        taskConditionList[i]= jsonpickle.encode(lex)
            validCondition=None
            invalidRetries=0
            validsubmission=hit.find('validsubmission')
            if validsubmission!=None:
                if validsubmission.find('condition')!=None:
                    lex = Lexer()
                    status = Status()
                    if not(lex.can_import(self.required_text(validsubmission, 'condition', where), status)):
                        raise ValueError(where+": "+status.error)
                    validCondition= jsonpickle.encode(lex)
                retries=validsubmission.find('invalidRetries')
                if retries!=None:
                    try:
                        invalidRetries=int(retries.text)
                    except (TypeError, ValueError):
                        raise ValueError(where+": invalidRetries "+str(retries.text)+" is not an integer")
            yield {'hitid' : hitid,
                   'exclusions' : exclusions,
                   'tasks' : tasks,
                   'validCondition':validCondition,
                   'invalidRetries':invalidRetries,
                   'taskconditions': taskConditionList}
    def get_sets(self):
        if self.sets!=None:
            for set in self.sets.iter('set'):
                name = self.required_text(set, 'name', 'A set').strip()
                members = self.split_list(set.find('members').text if set.find('members') is not None else None, 'Set '+name)
                for member in members:
                    yield {'name' : name,
                        'member' : member}
    def get_documents(self) :
        docs = {}
        if self.documents is not None :
            for doc in self.documents.iter('document') :
                name = self.required_text(doc, 'name', 'A document').strip()
                content = doc.find('content').text if doc.find('content') is not None else None
                if name in docs :
                    if docs[name] == content :
                        self.note('documents defined more than once (identical copies ignored)', name)
                    else :
                        self.note('documents defined more than once with different content (the last one is used)', name)
                docs[name] = content
        return docs
